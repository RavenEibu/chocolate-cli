# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The chocolate-cli authors
"""Memory <-> DeviceConfig <-> TOML serialization, diffing, and safe flash write planning."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from .models import (
    CHOCOLATE,
    FLASH_PAGE,
    INTERFACES,
    INTERFACE_NAMES,
    MODE_ADDR,
    MODELS_BY_KEY,
    MSG_TYPE_CC,
    MSG_TYPE_NOTE_OFF,
    MSG_TYPE_NOTE_ON,
    MSG_TYPE_PC,
    PEDALS,
    SLOT_LEN,
    SLOTS,
    BankMessage,
    ChocolateError,
    CustomControlEntry,
    DeviceConfig,
    ExpressionCode,
    HardwareModel,
    InterfaceConfig,
    PedalConfig,
    bank_labels_for_mode,
    parse_working_mode,
    working_mode_label,
    working_mode_slug,
)


# ------------------------------------------------------------------ Memory <-> DeviceConfig

def decode_bank(rec: bytes | bytearray, offset: int) -> list[BankMessage]:
    """Decode up to 16 MIDI message slots from a pedal record starting at `offset`."""
    msgs: list[BankMessage] = []
    for slot in range(SLOTS):
        base = offset + slot * SLOT_LEN
        active, ch_zero, msg_type, d1, d2 = rec[base : base + SLOT_LEN]
        if active == 0:
            break
        if active == 1:
            msgs.append(BankMessage(channel=ch_zero + 1, msg_type=msg_type, data1=d1, data2=d2))
    return msgs


def encode_bank(rec: bytearray, offset: int, msgs: list[BankMessage]) -> None:
    """Encode a list of up to 16 BankMessage items into a pedal record buffer."""
    if len(msgs) > SLOTS:
        raise ChocolateError(f"A pedal bank supports at most {SLOTS} messages (got {len(msgs)})")
    for slot in range(SLOTS):
        base = offset + slot * SLOT_LEN
        if slot < len(msgs):
            m = msgs[slot]
            rec[base : base + SLOT_LEN] = bytes([1, m.channel - 1, m.msg_type, m.data1, m.data2])
        else:
            rec[base : base + SLOT_LEN] = bytes(SLOT_LEN)


def decode_codes(model: HardwareModel, mem: bytes | bytearray) -> list[ExpressionCode]:
    """Decode active Expression / TRS-MIDI code rows."""
    out: list[ExpressionCode] = []
    for slot in range(SLOTS):
        base = model.codes_addr + slot * SLOT_LEN
        active, ch_zero, cc, loose, step_on = mem[base : base + SLOT_LEN]
        if active == 1:
            out.append(ExpressionCode(channel=ch_zero + 1, cc=cc, loose=loose, step_on=step_on))
        elif active == 0:
            break
    return out


def encode_codes(model: HardwareModel, mem: bytearray, codes: list[ExpressionCode]) -> None:
    """Encode Expression / TRS-MIDI code rows into device memory."""
    if len(codes) > SLOTS:
        raise ChocolateError(f"Expression/TRS-MIDI table supports at most {SLOTS} rows")
    for slot in range(SLOTS):
        base = model.codes_addr + slot * SLOT_LEN
        if slot < len(codes):
            c = codes[slot]
            mem[base : base + SLOT_LEN] = bytes([1, c.channel - 1, c.cc, c.loose, c.step_on])
        else:
            mem[base : base + SLOT_LEN] = bytes(SLOT_LEN)


def decode_memory(model: HardwareModel, mem: bytes | bytearray) -> DeviceConfig:
    """Decode raw device memory bytes into a structured DeviceConfig."""
    if len(mem) != model.mem_size:
        raise ChocolateError(
            f"Memory size mismatch for {model.title}: expected {model.mem_size} bytes, got {len(mem)}"
        )
    pedals: dict[tuple[int, int], PedalConfig] = {}
    for g in range(1, model.groups + 1):
        for p in range(len(PEDALS)):
            addr = model.rec_addr(g, p)
            rec = mem[addr : addr + model.rec_len]
            pedals[(g, p)] = PedalConfig(
                working_mode=rec[0],
                bank_a=decode_bank(rec, 1),
                bank_b=decode_bank(rec, model.bank_b_offset),
            )
    itf = InterfaceConfig(
        interface_type=mem[model.interface_addr],
        codes=decode_codes(model, mem),
        polarity_reversal=bool(mem[model.polarity_addr]) if model.polarity_addr is not None else None,
    )
    groups = mem[model.group_count_addr] + 1 if model.group_count_addr is not None else None
    current = mem[model.current_group_addr] + 1 if model.current_group_addr is not None else None
    cc_entries: list[CustomControlEntry] | None = None
    if model.custom_control_addr is not None:
        base = model.custom_control_addr
        cc_entries = [
            CustomControlEntry(cc=mem[base + 2 * i], toggle=bool(mem[base + 2 * i + 1]))
            for i in range(len(PEDALS))
        ]
    return DeviceConfig(
        model_key=model.key,
        global_mode=mem[MODE_ADDR],
        interface=itf,
        pedals=pedals,
        custom_control=cc_entries,
        groups=groups,
        current_group=current,
    )


def apply_device_config(
    model: HardwareModel, base_mem: bytes | bytearray, config: DeviceConfig
) -> bytearray:
    """Overlay a DeviceConfig onto a copy of `base_mem`, preserving unmapped bytes."""
    if config.model_key != model.key:
        raise ChocolateError(
            f"Configuration is for model '{config.model_key}', but device is '{model.key}'"
        )
    if len(base_mem) != model.mem_size:
        raise ChocolateError(
            f"Base memory size mismatch: expected {model.mem_size}, got {len(base_mem)}"
        )
    new = bytearray(base_mem)
    new[MODE_ADDR] = config.global_mode

    if model.custom_control_addr is not None and config.custom_control is not None:
        base = model.custom_control_addr
        for i, entry in enumerate(config.custom_control[: len(PEDALS)]):
            new[base + 2 * i] = entry.cc
            new[base + 2 * i + 1] = int(entry.toggle)

    for (g, p), pedal_cfg in config.pedals.items():
        addr = model.rec_addr(g, p)
        rec = bytearray(new[addr : addr + model.rec_len])
        rec[0] = pedal_cfg.working_mode
        if decode_bank(rec, 1) != pedal_cfg.bank_a:
            encode_bank(rec, 1, pedal_cfg.bank_a)
        if decode_bank(rec, model.bank_b_offset) != pedal_cfg.bank_b:
            encode_bank(rec, model.bank_b_offset, pedal_cfg.bank_b)
        new[addr : addr + model.rec_len] = rec

    new[model.interface_addr] = config.interface.interface_type
    if decode_codes(model, new) != config.interface.codes:
        encode_codes(model, new, config.interface.codes)
    if model.polarity_addr is not None and config.interface.polarity_reversal is not None:
        new[model.polarity_addr] = int(config.interface.polarity_reversal)

    if model.groups > 1:
        if config.groups is not None and model.group_count_addr is not None:
            new[model.group_count_addr] = config.groups - 1
        if config.current_group is not None and model.current_group_addr is not None:
            new[model.current_group_addr] = config.current_group - 1
        n_groups = new[model.group_count_addr] + 1
        cur_group = new[model.current_group_addr] + 1
        if cur_group > n_groups:
            raise ChocolateError(
                f"current_group ({cur_group}) cannot exceed groups ({n_groups})"
            )

    return new


# ------------------------------------------------------------------ DeviceConfig <-> TOML

def _escape_toml_str(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _format_pedal_toml(pedal: PedalConfig, header: str) -> list[str]:
    slug = working_mode_slug(pedal.working_mode)
    mode_val = f'"{slug}"' if not slug.isdigit() else slug
    label_a, label_b = bank_labels_for_mode(pedal.working_mode)
    out = [
        f"[{header}]",
        f"mode = {mode_val}  # {working_mode_label(pedal.working_mode)}",
    ]
    for key, msgs, comment in (
        ("bank_a", pedal.bank_a, label_a),
        ("bank_b", pedal.bank_b, label_b),
    ):
        if msgs:
            out.append(f"{key} = [  # {comment}")
            for m in msgs:
                out.append(f"  {m.to_toml_inline()},")
            out.append("]")
        else:
            out.append(f"{key} = []  # {comment}")
    out.append("")
    return out


def config_to_toml(config: DeviceConfig) -> str:
    """Serialize a DeviceConfig into a clean, human-editable English TOML string."""
    model = config.model
    gslug = model.global_mode_slug(config.global_mode)
    gmode_val = f'"{gslug}"' if not gslug.isdigit() else gslug

    out = [
        f"# {model.title} configuration profile",
        "# Messages: { pc = N }, { cc = N, value = V }, { note_on = N, velocity = V },",
        "#           { note_off = N, velocity = V }; 'ch' is optional (default 1).",
        f'model = "{model.key}"',
        f"global_mode = {gmode_val}  # {model.global_mode_label(config.global_mode)}",
    ]
    if config.description:
        out.append(f'description = "{_escape_toml_str(config.description)}"')
    if model.groups > 1:
        if config.groups is not None:
            out.append(f"groups = {config.groups}  # Max Group Count (1-{model.groups})")
        if config.current_group is not None:
            out.append(f"current_group = {config.current_group}  # Active group")
    out.append("")

    # [interface]
    it = config.interface.interface_type
    it_name = INTERFACE_NAMES.get(it)
    it_val = f'"{it_name}"' if it_name is not None else str(it)
    out.append("[interface]")
    out.append(f'type = {it_val}  # "expression" or "trs-midi"')
    if model.polarity_addr is not None and config.interface.polarity_reversal is not None:
        out.append(
            f"polarity_reversal = {'true' if config.interface.polarity_reversal else 'false'}"
        )
    if config.interface.codes:
        out.append("codes = [  # Up to 16 Expression / TRS-MIDI mappings")
        for c in config.interface.codes:
            out.append(f"  {c.to_toml_inline()},")
        out.append("]")
    else:
        out.append("codes = []")
    out.append("")

    if model.custom_control_addr is not None and config.custom_control is not None:
        out.append("[custom_control]  # Used when global_mode = \"custom-control\" (mode 7)")
        for name, entry in zip(PEDALS, config.custom_control):
            tog = "true" if entry.toggle else "false"
            out.append(f"{name} = {{ cc = {entry.cc}, toggle = {tog} }}")
        out.append("")

    # Pedals
    if model.groups == 1:
        for p, name in enumerate(PEDALS):
            pedal = config.pedals.get((1, p), PedalConfig())
            out += _format_pedal_toml(pedal, name)
    else:
        active_groups = config.groups or model.groups
        for g in range(1, model.groups + 1):
            if g > active_groups:
                out.append(f"# Group {g} (inactive: above groups = {active_groups})")
            for p, name in enumerate(PEDALS):
                pedal = config.pedals.get((g, p), PedalConfig())
                out += _format_pedal_toml(pedal, f"group{g}.{name}")

    return "\n".join(out).rstrip() + "\n"


def _req_int(item: dict, key: str, lo: int, hi: int, where: str, default: int | None = None) -> int:
    val = item.get(key, default)
    if not isinstance(val, int) or isinstance(val, bool) or not (lo <= val <= hi):
        if default is None:
            raise ChocolateError(f"{where}: '{key}' is required and must be an integer ({lo}..{hi})")
        raise ChocolateError(f"{where}: '{key}' must be an integer ({lo}..{hi})")
    return val


def _parse_msg(item: object, where: str) -> BankMessage:
    if not isinstance(item, dict):
        raise ChocolateError(f"{where}: each message must be an inline table, e.g. {{ pc = 5 }}")
    keys = set(item)
    ch = _req_int(item, "ch", 1, 16, where, default=1)

    if "raw_type" in keys:
        extra = keys - {"raw_type", "data1", "data2", "ch"}
        if extra:
            raise ChocolateError(f"{where}: unknown key(s): {', '.join(sorted(extra))}")
        return BankMessage(
            channel=ch,
            msg_type=_req_int(item, "raw_type", 0, 255, where),
            data1=_req_int(item, "data1", 0, 127, where),
            data2=_req_int(item, "data2", 0, 127, where, default=0),
        )

    kinds = [k for k in ("pc", "cc", "note_on", "note_off") if k in keys]
    if len(kinds) != 1:
        raise ChocolateError(
            f"{where}: specify exactly one of 'pc', 'cc', 'note_on', 'note_off', or 'raw_type'"
        )
    kind = kinds[0]
    if kind == "pc":
        extra = keys - {"pc", "ch"}
        if extra:
            raise ChocolateError(f"{where}: unexpected key(s) for PC: {', '.join(sorted(extra))}")
        return BankMessage(channel=ch, msg_type=MSG_TYPE_PC, data1=_req_int(item, "pc", 0, 127, where))
    if kind == "cc":
        extra = keys - {"cc", "value", "ch"}
        if extra:
            raise ChocolateError(f"{where}: unexpected key(s) for CC: {', '.join(sorted(extra))}")
        return BankMessage(
            channel=ch,
            msg_type=MSG_TYPE_CC,
            data1=_req_int(item, "cc", 0, 127, where),
            data2=_req_int(item, "value", 0, 127, where),
        )
    if kind == "note_on":
        extra = keys - {"note_on", "velocity", "ch"}
        if extra:
            raise ChocolateError(f"{where}: unexpected key(s) for note_on: {', '.join(sorted(extra))}")
        return BankMessage(
            channel=ch,
            msg_type=MSG_TYPE_NOTE_ON,
            data1=_req_int(item, "note_on", 0, 127, where),
            data2=_req_int(item, "velocity", 0, 127, where, default=127),
        )
    extra = keys - {"note_off", "velocity", "ch"}
    if extra:
        raise ChocolateError(f"{where}: unexpected key(s) for note_off: {', '.join(sorted(extra))}")
    return BankMessage(
        channel=ch,
        msg_type=MSG_TYPE_NOTE_OFF,
        data1=_req_int(item, "note_off", 0, 127, where),
        data2=_req_int(item, "velocity", 0, 127, where, default=0),
    )


def _parse_pedal_section(sec: object, where: str, fallback: PedalConfig | None = None) -> PedalConfig:
    if not isinstance(sec, dict):
        raise ChocolateError(f"[{where}]: must be a TOML table")
    allowed = {"mode", "bank_a", "bank_b", "short", "long", "press", "release"}
    extra = set(sec) - allowed
    if extra:
        raise ChocolateError(f"[{where}]: unknown key(s): {', '.join(sorted(extra))}")

    bank_a_keys = [k for k in ("bank_a", "short", "press") if k in sec]
    bank_b_keys = [k for k in ("bank_b", "long", "release") if k in sec]
    if len(bank_a_keys) > 1:
        raise ChocolateError(f"[{where}]: specify only one of {', '.join(bank_a_keys)}")
    if len(bank_b_keys) > 1:
        raise ChocolateError(f"[{where}]: specify only one of {', '.join(bank_b_keys)}")

    if "mode" in sec:
        wm = parse_working_mode(sec["mode"])
    elif "press" in sec or "release" in sec:
        wm = 2
    elif fallback is not None:
        wm = fallback.working_mode
    else:
        wm = 4

    def parse_bank_list(keys_found: list[str], default_list: list[BankMessage]) -> list[BankMessage]:
        if not keys_found:
            return list(default_list)
        key = keys_found[0]
        items = sec[key]
        if not isinstance(items, list):
            raise ChocolateError(f"[{where}].{key}: must be a list")
        if len(items) > SLOTS:
            raise ChocolateError(f"[{where}].{key}: at most {SLOTS} messages allowed")
        return [_parse_msg(it, f"[{where}].{key}[{idx + 1}]") for idx, it in enumerate(items)]

    bank_a = parse_bank_list(bank_a_keys, fallback.bank_a if fallback else [])
    bank_b = parse_bank_list(bank_b_keys, fallback.bank_b if fallback else [])
    return PedalConfig(working_mode=wm, bank_a=bank_a, bank_b=bank_b)


def _parse_code(item: object, where: str) -> ExpressionCode:
    if not isinstance(item, dict):
        raise ChocolateError(f"{where}: each code must be an inline table")
    extra = set(item) - {"ch", "cc", "loose", "step_on"}
    if extra:
        raise ChocolateError(f"{where}: unknown key(s): {', '.join(sorted(extra))}")
    return ExpressionCode(
        channel=_req_int(item, "ch", 1, 16, where, default=1),
        cc=_req_int(item, "cc", 0, 127, where),
        loose=_req_int(item, "loose", 0, 127, where),
        step_on=_req_int(item, "step_on", 0, 127, where),
    )


def _parse_interface(sec: object, model: HardwareModel, fallback: InterfaceConfig) -> InterfaceConfig:
    if not isinstance(sec, dict):
        raise ChocolateError("[interface]: must be a TOML table")
    allowed = {"type", "codes"} | ({"polarity_reversal"} if model.polarity_addr is not None else set())
    extra = set(sec) - allowed
    if extra:
        hint = " (polarity_reversal is only supported on Chocolate Plus)" if "polarity_reversal" in extra else ""
        raise ChocolateError(f"[interface]: unknown key(s): {', '.join(sorted(extra))}{hint}")

    it_type = fallback.interface_type
    if "type" in sec:
        raw_t = sec["type"]
        if isinstance(raw_t, str) and raw_t in INTERFACES:
            it_type = INTERFACES[raw_t]
        elif isinstance(raw_t, int) and not isinstance(raw_t, bool) and 0 <= raw_t <= 255:
            it_type = raw_t
        else:
            raise ChocolateError('[interface].type: use "expression" or "trs-midi"')

    polarity = fallback.polarity_reversal
    if "polarity_reversal" in sec:
        if not isinstance(sec["polarity_reversal"], bool):
            raise ChocolateError("[interface].polarity_reversal: must be true or false")
        polarity = sec["polarity_reversal"]

    codes = list(fallback.codes)
    if "codes" in sec:
        raw_codes = sec["codes"]
        if not isinstance(raw_codes, list):
            raise ChocolateError("[interface].codes: must be a list")
        if len(raw_codes) > SLOTS:
            raise ChocolateError(f"[interface].codes: at most {SLOTS} entries allowed")
        codes = [_parse_code(c, f"[interface].codes[{idx + 1}]") for idx, c in enumerate(raw_codes)]

    return InterfaceConfig(interface_type=it_type, codes=codes, polarity_reversal=polarity)


def parse_toml(
    text: str,
    expected_model: HardwareModel | None = None,
    base_config: DeviceConfig | None = None,
    source_name: str = "<toml>",
) -> DeviceConfig:
    """Parse TOML text into a DeviceConfig, optionally overlaying onto `base_config`."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ChocolateError(f"{source_name}: invalid TOML: {exc}") from exc

    file_model_key = raw.pop("model", None)
    if file_model_key is not None:
        if file_model_key not in MODELS_BY_KEY:
            raise ChocolateError(
                f"{source_name}: unknown model '{file_model_key}' (use 'chocolate' or 'plus')"
            )
        model = MODELS_BY_KEY[file_model_key]
        if expected_model is not None and model.key != expected_model.key:
            raise ChocolateError(
                f"{source_name} is for '{model.key}', but target device is '{expected_model.key}'"
            )
    elif expected_model is not None:
        model = expected_model
    elif base_config is not None:
        model = base_config.model
    else:
        model = CHOCOLATE

    result = (
        DeviceConfig(
            model_key=base_config.model_key,
            global_mode=base_config.global_mode,
            interface=InterfaceConfig(
                interface_type=base_config.interface.interface_type,
                codes=list(base_config.interface.codes),
                polarity_reversal=base_config.interface.polarity_reversal,
            ),
            pedals={
                k: PedalConfig(
                    working_mode=v.working_mode,
                    bank_a=list(v.bank_a),
                    bank_b=list(v.bank_b),
                )
                for k, v in base_config.pedals.items()
            },
            custom_control=(
                [CustomControlEntry(cc=e.cc, toggle=e.toggle) for e in base_config.custom_control]
                if base_config.custom_control is not None
                else None
            ),
            groups=base_config.groups,
            current_group=base_config.current_group,
            description=base_config.description,
        )
        if base_config is not None and base_config.model_key == model.key
        else DeviceConfig(
            model_key=model.key,
            global_mode=model.mode_advanced,
            interface=InterfaceConfig(
                interface_type=1,
                codes=[],
                polarity_reversal=False if model.polarity_addr is not None else None,
            ),
            pedals={
                (g, p): PedalConfig(working_mode=4)
                for g in range(1, model.groups + 1)
                for p in range(len(PEDALS))
            },
            custom_control=None,
            groups=model.groups if model.groups > 1 else None,
            current_group=1 if model.groups > 1 else None,
        )
    )

    desc = raw.pop("description", None)
    if desc is not None:
        if not isinstance(desc, str):
            raise ChocolateError(f"{source_name}: 'description' must be a string")
        result.description = desc

    if "global_mode" in raw:
        result.global_mode = model.parse_global_mode(raw.pop("global_mode"))

    if "interface" in raw:
        result.interface = _parse_interface(raw.pop("interface"), model, result.interface)

    if "custom_control" in raw:
        cc_sec = raw.pop("custom_control")
        if model.custom_control_addr is None:
            raise ChocolateError(f"{source_name}: [custom_control] is only supported on M-VAVE Chocolate")
        if not isinstance(cc_sec, dict):
            raise ChocolateError(f"{source_name}: [custom_control] must be a TOML table")
        extra_cc = set(cc_sec) - set(PEDALS)
        if extra_cc:
            raise ChocolateError(
                f"{source_name}: [custom_control] unknown key(s): {', '.join(sorted(extra_cc))}"
            )
        entries = (
            list(result.custom_control)
            if result.custom_control is not None
            else [CustomControlEntry(cc=50 + i, toggle=False) for i in range(4)]
        )
        for idx, name in enumerate(PEDALS):
            if name in cc_sec:
                item = cc_sec[name]
                if not isinstance(item, dict):
                    raise ChocolateError(f"[custom_control].{name}: must be a table, e.g. {{ cc = 50, toggle = true }}")
                extra_k = set(item) - {"cc", "toggle"}
                if extra_k:
                    raise ChocolateError(f"[custom_control].{name}: unknown key(s): {', '.join(sorted(extra_k))}")
                cc_val = _req_int(item, "cc", 0, 127, f"[custom_control].{name}")
                tog_val = item.get("toggle", entries[idx].toggle)
                if not isinstance(tog_val, bool):
                    raise ChocolateError(f"[custom_control].{name}: 'toggle' must be true or false")
                entries[idx] = CustomControlEntry(cc=cc_val, toggle=tog_val)
        result.custom_control = entries

    groups_val = raw.pop("groups", None)
    current_val = raw.pop("current_group", None)
    if model.groups == 1:
        if groups_val is not None or current_val is not None:
            raise ChocolateError(
                f"{source_name}: 'groups' and 'current_group' are only supported on Chocolate Plus"
            )
        if any(k.startswith("group") for k in raw):
            raise ChocolateError(
                f"{source_name}: M-VAVE Chocolate has no groups; use [A]..[D]"
            )
        extra = set(raw) - set(PEDALS)
        if extra:
            raise ChocolateError(
                f"{source_name}: unknown section(s): {', '.join(sorted(extra))} (use A, B, C, D)"
            )
        for name, sec in raw.items():
            idx = PEDALS.index(name)
            result.pedals[(1, idx)] = _parse_pedal_section(sec, name, result.pedals.get((1, idx)))
    else:
        if set(raw) & set(PEDALS):
            raise ChocolateError(
                f"{source_name}: Chocolate Plus uses [group1.A]..[group{model.groups}.D]"
            )
        for key, sec in raw.items():
            m = re.fullmatch(r"group([1-9])", key)
            if not m or not (1 <= int(m.group(1)) <= model.groups):
                raise ChocolateError(
                    f"{source_name}: unknown section [{key}] (use group1..group{model.groups})"
                )
            g = int(m.group(1))
            if not isinstance(sec, dict) or (set(sec) - set(PEDALS)):
                raise ChocolateError(f"[{key}]: use subsections [{key}.A]..[{key}.D]")
            for name, psec in sec.items():
                idx = PEDALS.index(name)
                result.pedals[(g, idx)] = _parse_pedal_section(
                    psec, f"{key}.{name}", result.pedals.get((g, idx))
                )
        if groups_val is not None:
            if not isinstance(groups_val, int) or isinstance(groups_val, bool) or not (1 <= groups_val <= model.groups):
                raise ChocolateError(f"{source_name}: 'groups' must be an integer 1..{model.groups}")
            result.groups = groups_val
        if current_val is not None:
            if not isinstance(current_val, int) or isinstance(current_val, bool) or not (1 <= current_val <= model.groups):
                raise ChocolateError(f"{source_name}: 'current_group' must be an integer 1..{model.groups}")
            result.current_group = current_val
        if result.groups is not None and result.current_group is not None and result.current_group > result.groups:
            raise ChocolateError(
                f"{source_name}: current_group ({result.current_group}) exceeds groups ({result.groups})"
            )

    return result


def load_toml_file(
    path: str | Path,
    expected_model: HardwareModel | None = None,
    base_config: DeviceConfig | None = None,
) -> DeviceConfig:
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise ChocolateError(f"Cannot read {p}: {exc}") from exc
    return parse_toml(text, expected_model=expected_model, base_config=base_config, source_name=str(p))


# ------------------------------------------------------------------ Diff & Flash Write Plan

def single_bytes(model: HardwareModel) -> list[int]:
    addrs = [MODE_ADDR, model.interface_addr]
    if model.custom_control_addr is not None:
        addrs += list(range(model.custom_control_addr, model.custom_control_addr + 2 * len(PEDALS)))
    if model.groups > 1:
        addrs += [model.group_count_addr, model.current_group_addr]
    if model.polarity_addr is not None:
        addrs.append(model.polarity_addr)
    return addrs


def all_records(model: HardwareModel) -> list[tuple[int, int]]:
    return [(g, p) for g in range(1, model.groups + 1) for p in range(len(PEDALS))]


def regions(model: HardwareModel) -> list[tuple[int, int]]:
    """Memory regions written as whole records: expression codes + all pedal records."""
    return [model.codes_region] + [
        (model.rec_addr(g, p), model.rec_len) for g, p in all_records(model)
    ]


def split_pages(addr: int, data: bytes | bytearray) -> list[tuple[int, bytes]]:
    """Split a write into chunks that never cross a 256-byte flash page boundary
    and never cover an aligned page in a single write (workaround for firmware flash bug).

    When a chunk starts at a page boundary (addr % 256 == 0) with length > 1,
    byte 0 of that page is split out as a separate 1-byte write performed last.
    """
    raw = bytes(data)
    out: list[tuple[int, bytes]] = []
    deferred: list[tuple[int, bytes]] = []
    while raw:
        n = min(len(raw), FLASH_PAGE - (addr % FLASH_PAGE))
        if addr % FLASH_PAGE == 0 and n > 1:
            deferred.append((addr, raw[:1]))
            addr += 1
            raw = raw[1:]
            n -= 1
        out.append((addr, raw[:n]))
        addr += n
        raw = raw[n:]
    return out + deferred


def plan_writes(
    model: HardwareModel, old: bytes | bytearray, new: bytes | bytearray
) -> list[tuple[int, bytes]]:
    """Compute minimal, flash-safe (addr, data) write operations from `old` to `new`."""
    writes: list[tuple[int, bytes]] = [
        (a, bytes(new[a : a + 1])) for a in single_bytes(model) if old[a] != new[a]
    ]
    for a, length in regions(model):
        if old[a : a + length] != new[a : a + length]:
            writes.extend(split_pages(a, new[a : a + length]))
    return writes


def describe_address(model: HardwareModel, addr: int) -> str:
    """Human-readable label for a memory address."""
    names: dict[int | None, str] = {
        MODE_ADDR: "Global Mode",
        model.interface_addr: "Interface Type",
        model.polarity_addr: "Polarity Reversal",
        model.codes_region[0]: "Expression / TRS-MIDI Codes",
        model.group_count_addr: "Max Group Count",
        model.current_group_addr: "Current Group",
    }
    if addr in names:
        return names[addr]
    if model.custom_control_addr is not None:
        cc0 = model.custom_control_addr
        if cc0 <= addr < cc0 + 2 * len(PEDALS):
            p_idx = (addr - cc0) // 2
            return f"Custom Control (Pedal {PEDALS[p_idx]})"
    codes_start, codes_len = model.codes_region
    if codes_start <= addr < codes_start + codes_len:
        return "Expression / TRS-MIDI Codes"
    if addr >= model.rec0:
        idx = (addr - model.rec0) // model.rec_len
        g, p = divmod(idx, 4)
        if 0 <= p < len(PEDALS) and g < model.groups:
            return f"Group {g + 1}, Pedal {PEDALS[p]}" if model.groups > 1 else f"Pedal {PEDALS[p]}"
    return f"Memory @ 0x{addr:04X}"


def diff_configs(old_cfg: DeviceConfig, new_cfg: DeviceConfig) -> list[str]:
    """Return human-readable change lines comparing `old_cfg` to `new_cfg`."""
    model = old_cfg.model
    changes: list[str] = []

    if old_cfg.global_mode != new_cfg.global_mode:
        changes.append(
            f"Global Mode: {model.global_mode_label(old_cfg.global_mode)} -> "
            f"{model.global_mode_label(new_cfg.global_mode)}"
        )

    if old_cfg.interface.interface_type != new_cfg.interface.interface_type:
        old_it = INTERFACE_NAMES.get(old_cfg.interface.interface_type, str(old_cfg.interface.interface_type))
        new_it = INTERFACE_NAMES.get(new_cfg.interface.interface_type, str(new_cfg.interface.interface_type))
        changes.append(f"Interface Type: {old_it} -> {new_it}")

    if old_cfg.interface.polarity_reversal != new_cfg.interface.polarity_reversal:
        changes.append(
            f"Polarity Reversal: {old_cfg.interface.polarity_reversal} -> {new_cfg.interface.polarity_reversal}"
        )

    if old_cfg.interface.codes != new_cfg.interface.codes:
        changes.append(
            f"Expression/TRS-MIDI Codes: {len(old_cfg.interface.codes)} -> {len(new_cfg.interface.codes)} entries"
        )

    if old_cfg.groups != new_cfg.groups:
        changes.append(f"Max Group Count: {old_cfg.groups} -> {new_cfg.groups}")

    if old_cfg.current_group != new_cfg.current_group:
        changes.append(f"Current Group: {old_cfg.current_group} -> {new_cfg.current_group}")

    if (
        old_cfg.custom_control is not None
        and new_cfg.custom_control is not None
        and old_cfg.custom_control != new_cfg.custom_control
    ):
        for name, oe, ne in zip(PEDALS, old_cfg.custom_control, new_cfg.custom_control):
            if oe != ne:
                changes.append(f"Custom Control {name}: {oe.summary()} -> {ne.summary()}")

    for g in range(1, model.groups + 1):
        for p, name in enumerate(PEDALS):
            op = old_cfg.pedals.get((g, p), PedalConfig())
            np = new_cfg.pedals.get((g, p), PedalConfig())
            if op != np:
                label = f"Group {g} Pedal {name}" if model.groups > 1 else f"Pedal {name}"
                changes.append(f"{label}: {op.summary()} -> {np.summary()}")

    return changes
