"""Pure-Python ICC v4 + Microsoft MHC2 GPU calibration profile generator & Windows 11 WCS associator.

Generates compliant ICC display profiles embedding Microsoft's `MHC2` private tag
(GPU-accelerated 3x4 XYZ matrix + 16-bit S15Fixed16 1D LUTs) for Windows 11 ACM/HDR
and per-monitor hardware color pipelines, with zero external dependencies.

Architecture:
- `MagSetFullscreenColorEffect` remains the default session-bound engine because DWM
  automatically reverts it if the daemon terminates.
- `mhc2` provides an opt-in per-monitor hardware-pipeline path via `paperscreen profile`
  (`--export`, `--apply`, `--reset`, `--list`), recording installed associations in
  `state.json` so `--reset` and `doctor --repair` cleanly restore display defaults.
"""

from __future__ import annotations

import ctypes
import datetime
import hashlib
import os
import struct
import sys
from ctypes import wintypes
from typing import Dict, List, Optional, Tuple

from . import color_matrix, config, logger, signals, winlib

# WCS_PROFILE_MANAGEMENT_SCOPE (icm.h)
WCS_PROFILE_MANAGEMENT_SCOPE_SYSTEM_WIDE = 0
WCS_PROFILE_MANAGEMENT_SCOPE_CURRENT_USER = 1

# D50 PCS Illuminant (ICC spec)
_D50_XYZ = (0.9642, 1.0000, 0.8249)
_D65_XYZ = (0.95047, 1.0000, 1.08883)

# Standard D50-adapted sRGB primaries (ICC spec)
_SRGB_D50_R = (0.4360747, 0.2225045, 0.0139322)
_SRGB_D50_G = (0.3850649, 0.7168786, 0.0971045)
_SRGB_D50_B = (0.1430804, 0.0606169, 0.7141733)


def _s15fixed16(val: float) -> int:
    """Convert float to ICC s15Fixed16Number signed 32-bit integer."""
    scaled = int(round(val * 65536.0))
    return max(-0x80000000, min(0x7FFFFFFF, scaled))


def _pack_s15fixed16(val: float) -> bytes:
    return struct.pack(">i", _s15fixed16(val))


def _pack_xyz_tag(xyz: Tuple[float, float, float]) -> bytes:
    return b"XYZ " + b"\x00\x00\x00\x00" + struct.pack(
        ">iii", _s15fixed16(xyz[0]), _s15fixed16(xyz[1]), _s15fixed16(xyz[2])
    )


def _pack_mluc_tag(text: str) -> bytes:
    encoded = text.encode("utf-16-be")
    # Header (16) + 1 record (12) + string
    return (
        b"mluc"
        + b"\x00\x00\x00\x00"
        + struct.pack(">II", 1, 12)
        + b"enUS"
        + struct.pack(">II", len(encoded), 28)
        + encoded
    )


def _pack_srgb_para_trc() -> bytes:
    """ICC parametricCurveType (function type 3: IEC 61966-2-1 sRGB TRC)."""
    # Y = (aX + b)^g for X >= d; Y = cX for X < d
    params = (2.4, 1.0 / 1.055, 0.055 / 1.055, 1.0 / 12.92, 0.04045)
    return (
        b"para"
        + b"\x00\x00\x00\x00"
        + struct.pack(">HH", 3, 0)
        + b"".join(_pack_s15fixed16(p) for p in params)
    )


def _pack_sf32_tag(values: List[float]) -> bytes:
    return b"sf32" + b"\x00\x00\x00\x00" + b"".join(_pack_s15fixed16(v) for v in values)


def build_mhc2_tag(
    matrix_3x3_xyz: color_matrix.Mat3,
    lut_r: List[float],
    lut_g: List[float],
    lut_b: List[float],
    min_nits: float = 0.05,
    peak_nits: float = 250.0,
) -> bytes:
    """Build Microsoft MHC2Type private ICC tag (signature 0x4D484332).

    Layout (all offsets relative to tag start):
      0..3   : 'MHC2'
      4..7   : 0 (reserved)
      8..11  : N (LUT entry count)
      12..15 : min_nits (s15Fixed16)
      16..19 : peak_nits (s15Fixed16)
      20..23 : offset to 3x4 XYZ matrix (36)
      24..27 : offset to Red sf32 LUT
      28..31 : offset to Green sf32 LUT
      32..35 : offset to Blue sf32 LUT
    """
    n = len(lut_r)
    if len(lut_g) != n or len(lut_b) != n:
        raise ValueError("R, G, B 1D LUT lengths must match")

    mat_3x4 = []
    for row in matrix_3x3_xyz:
        mat_3x4.extend([row[0], row[1], row[2], 0.0])
    mat_bytes = b"".join(_pack_s15fixed16(v) for v in mat_3x4)  # 48 bytes

    lut_r_bytes = _pack_sf32_tag(lut_r)
    lut_g_bytes = _pack_sf32_tag(lut_g)
    lut_b_bytes = _pack_sf32_tag(lut_b)

    offset_mat = 36
    offset_r = offset_mat + len(mat_bytes)
    offset_g = offset_r + len(lut_r_bytes)
    offset_b = offset_g + len(lut_g_bytes)

    header = (
        b"MHC2"
        + struct.pack(">II", 0, n)
        + _pack_s15fixed16(min_nits)
        + _pack_s15fixed16(peak_nits)
        + struct.pack(">IIII", offset_mat, offset_r, offset_g, offset_b)
    )
    return header + mat_bytes + lut_r_bytes + lut_g_bytes + lut_b_bytes


def build_paper_icc(
    preset_name: str = "paper",
    kelvin: Optional[float] = None,
    desaturation: Optional[float] = None,
    black_floor: Optional[float] = None,
    white_ceiling: Optional[float] = None,
    contrast: Optional[float] = None,
    luminance: Optional[float] = None,
    peak_nits: float = 250.0,
    lut_size: int = 256,
) -> bytes:
    """Build a complete ICC v4.3 display profile embedding a PaperScreen MHC2 tag."""
    params = dict(color_matrix.PRESET_VALUES.get(preset_name, color_matrix.PRESET_VALUES["paper"]))
    k_cct = float(kelvin if kelvin is not None else params.get("kelvin", 4400))
    desat = float(desaturation if desaturation is not None else params.get("desaturation", 0.65))
    floor = float(black_floor if black_floor is not None else params.get("black_floor", 0.10))
    ceiling = float(white_ceiling if white_ceiling is not None else params.get("white_ceiling", 0.90))
    k_con = float(contrast if contrast is not None else params.get("contrast", 1.04))
    lm = float(luminance if luminance is not None else params.get("luminance", 1.0))

    # Build 3x3 XYZ-space transform:
    # 1. Bradford CAT from D65 -> target CCT (normalized so max sRGB channel <= 1.0)
    # 2. Blend toward achromatic luma in XYZ space for `desaturation`
    m_cat_srgb = color_matrix.bradford_srgb_matrix(k_cct, gamma_encoded=False)
    wr, wg, wb = color_matrix.LUMA_WEIGHTS["paper"]
    s = 1.0 - max(0.0, min(1.0, desat))
    d = 1.0 - s
    desat_srgb: color_matrix.Mat3 = tuple(
        tuple((s if r == c else 0.0) + d * (wr, wg, wb)[c] for c in range(3))
        for r in range(3)
    )  # type: ignore[assignment]
    # Compose in linear sRGB then convert back to XYZ: M_xyz = M_srgb_to_xyz @ M_cat @ desat_srgb @ M_xyz_to_srgb
    m_lin_srgb = color_matrix._mat3_mul(m_cat_srgb, desat_srgb)
    m_xyz = color_matrix._mat3_mul(
        color_matrix._M_SRGB_TO_XYZ,
        color_matrix._mat3_mul(m_lin_srgb, color_matrix._M_XYZ_TO_SRGB),
    )

    # 1D tone LUTs (black floor, white ceiling, contrast, luminance)
    n = max(16, min(4096, int(lut_size)))
    span = max(0.01, ceiling - floor)
    lut = []
    for i in range(n):
        x = i / float(n - 1)
        y = k_con * x + (1.0 - k_con) * 0.5
        out = max(0.0, min(1.0, lm * (floor + span * y)))
        lut.append(out)

    mhc2_bytes = build_mhc2_tag(
        m_xyz, lut, lut, lut, min_nits=0.05, peak_nits=float(peak_nits)
    )

    # Compute D65 -> D50 Bradford matrix for standard ICC `chad` tag
    chad_mat = color_matrix.bradford_cat_matrix(_D65_XYZ, _D50_XYZ)
    chad_flat = [chad_mat[r][c] for r in range(3) for c in range(3)]
    srgb_trc = _pack_srgb_para_trc()

    tags: List[Tuple[bytes, bytes]] = [
        (b"desc", _pack_mluc_tag(f"PaperScreen {preset_name.replace('_', ' ').title()} ({int(k_cct)}K MHC2)")),
        (b"cprt", _pack_mluc_tag("PaperScreen MIT License")),
        (b"wtpt", _pack_xyz_tag(_D65_XYZ)),
        (b"rXYZ", _pack_xyz_tag(_SRGB_D50_R)),
        (b"gXYZ", _pack_xyz_tag(_SRGB_D50_G)),
        (b"bXYZ", _pack_xyz_tag(_SRGB_D50_B)),
        (b"rTRC", srgb_trc),
        (b"gTRC", srgb_trc),
        (b"bTRC", srgb_trc),
        (b"chad", _pack_sf32_tag(chad_flat)),
        (b"MHC2", mhc2_bytes),
    ]

    # Align tag payloads to 4-byte boundaries
    tag_count = len(tags)
    table_size = 4 + tag_count * 12
    cur_offset = 128 + table_size
    tag_records = []
    payloads = []
    for sig, data in tags:
        pad = (4 - (len(data) % 4)) % 4
        padded = data + (b"\x00" * pad)
        tag_records.append(struct.pack(">4sII", sig, cur_offset, len(data)))
        payloads.append(padded)
        cur_offset += len(padded)

    total_size = cur_offset
    now = datetime.datetime.now(datetime.timezone.utc)
    hdr = bytearray(128)
    struct.pack_into(">I", hdr, 0, total_size)
    hdr[4:8] = b"MSFT"
    struct.pack_into(">I", hdr, 8, 0x04300000)
    hdr[12:16] = b"mntr"
    hdr[16:20] = b"RGB "
    hdr[20:24] = b"XYZ "
    struct.pack_into(">HHHHHH", hdr, 24, now.year, now.month, now.day, now.hour, now.minute, now.second)
    hdr[36:40] = b"acsp"
    hdr[40:44] = b"MSFT"
    struct.pack_into(">iii", hdr, 68, _s15fixed16(_D50_XYZ[0]), _s15fixed16(_D50_XYZ[1]), _s15fixed16(_D50_XYZ[2]))
    hdr[80:84] = b"PPSC"  # Creator signature

    raw_profile = bytearray(bytes(hdr) + struct.pack(">I", tag_count) + b"".join(tag_records) + b"".join(payloads))
    # Compute ICC v4 Profile ID (MD5 with flags, intent, profileID zeroed)
    raw_profile[84:100] = hashlib.md5(raw_profile).digest()
    return bytes(raw_profile)


def export_profile(output_path: str, preset_name: str = "paper", **icc_kwargs) -> str:
    """Write a PaperScreen MHC2 ICC profile to `output_path` and return its path."""
    data = build_paper_icc(preset_name=preset_name, **icc_kwargs)
    parent = os.path.dirname(os.path.abspath(output_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(output_path, "wb") as f:
        f.write(data)
    return os.path.abspath(output_path)


def enumerate_display_targets() -> List[dict]:
    """Enumerate active display targets with GPU Adapter LUID and sourceID via CCD."""
    if not winlib.IS_WINDOWS:
        return []
    u32 = winlib.user32()
    if not hasattr(u32, "GetDisplayConfigBufferSizes") or not hasattr(u32, "QueryDisplayConfig"):
        return []
    path_count = wintypes.UINT()
    mode_count = wintypes.UINT()
    if u32.GetDisplayConfigBufferSizes(
        winlib.QDC_ONLY_ACTIVE_PATHS, ctypes.byref(path_count), ctypes.byref(mode_count)
    ) != 0 or path_count.value == 0:
        return []
    paths = (winlib.DISPLAYCONFIG_PATH_INFO * path_count.value)()
    modes = (ctypes.c_byte * (mode_count.value * 64))()
    if u32.QueryDisplayConfig(
        winlib.QDC_ONLY_ACTIVE_PATHS,
        ctypes.byref(path_count),
        paths,
        ctypes.byref(mode_count),
        modes,
        None,
    ) != 0:
        return []

    targets = []
    for i in range(path_count.value):
        p = paths[i]
        tn = winlib.DISPLAYCONFIG_TARGET_DEVICE_NAME()
        tn.header.type = winlib.DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME
        tn.header.size = ctypes.sizeof(winlib.DISPLAYCONFIG_TARGET_DEVICE_NAME)
        tn.header.adapterId = p.targetInfo.adapterId
        tn.header.id = p.targetInfo.id
        ok = u32.DisplayConfigGetDeviceInfo(ctypes.byref(tn)) == 0
        targets.append({
            "index": i,
            "name": tn.monitorFriendlyDeviceName if ok else f"Display {i+1}",
            "adapter_low": int(p.sourceInfo.adapterId.LowPart),
            "adapter_high": int(p.sourceInfo.adapterId.HighPart),
            "source_id": int(p.sourceInfo.id),
            "target_id": int(p.targetInfo.id),
        })
    return targets


def _mscms() -> ctypes.WinDLL:
    return ctypes.WinDLL("mscms", use_last_error=True)


def install_and_associate(
    preset_name: str = "paper",
    target_index: int = 0,
    advanced_color: bool = False,
    **icc_kwargs,
) -> dict:
    """Generate, install, and associate an MHC2 ICC profile with a display via Windows 11 WCS."""
    if sys.platform != "win32":
        return {"ok": False, "error": "Windows only"}

    targets = enumerate_display_targets()
    if not targets or target_index < 0 or target_index >= len(targets):
        return {"ok": False, "error": f"Display target index {target_index} not found"}

    t = targets[target_index]
    profile_dir = os.path.join(config.config_dir(), "profiles")
    os.makedirs(profile_dir, exist_ok=True)
    icc_name = f"PaperScreen_{preset_name}_t{target_index}.icm"
    icc_path = export_profile(os.path.join(profile_dir, icc_name), preset_name=preset_name, **icc_kwargs)

    mscms = _mscms()
    mscms.InstallColorProfileW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    mscms.InstallColorProfileW.restype = wintypes.BOOL
    if not mscms.InstallColorProfileW(None, icc_path):
        err = ctypes.GetLastError()
        logger.debug(f"InstallColorProfileW returned False (err={err})")

    luid = winlib.LUID(LowPart=t["adapter_low"], HighPart=t["adapter_high"])
    if hasattr(mscms, "ColorProfileAddDisplayAssociation"):
        mscms.ColorProfileAddDisplayAssociation.argtypes = [
            wintypes.UINT, wintypes.LPCWSTR, winlib.LUID, wintypes.UINT, wintypes.BOOL, wintypes.BOOL
        ]
        mscms.ColorProfileAddDisplayAssociation.restype = ctypes.c_long
        hr = mscms.ColorProfileAddDisplayAssociation(
            WCS_PROFILE_MANAGEMENT_SCOPE_CURRENT_USER,
            icc_name,
            luid,
            wintypes.UINT(t["source_id"]),
            True,
            bool(advanced_color),
        )
        if hr != 0:
            return {"ok": False, "error": f"ColorProfileAddDisplayAssociation HRESULT=0x{hr & 0xFFFFFFFF:08X}", "path": icc_path}
    else:
        return {"ok": False, "error": "ColorProfileAddDisplayAssociation requires Windows 11"}

    j = signals.load()
    installed = list(j.get("mhc2_profiles", []))
    installed.append({
        "profile_name": icc_name,
        "path": icc_path,
        "adapter_low": t["adapter_low"],
        "adapter_high": t["adapter_high"],
        "source_id": t["source_id"],
        "advanced_color": bool(advanced_color),
        "target_name": t["name"],
    })
    signals.update(mhc2_profiles=installed)
    return {"ok": True, "profile": icc_name, "target": t["name"], "path": icc_path}


def reset_profiles() -> dict:
    """Disassociate and uninstall all PaperScreen MHC2 profiles recorded in state.json."""
    if sys.platform != "win32":
        return {"removed": [], "failed": []}

    j = signals.load()
    installed = list(j.get("mhc2_profiles", []))
    if not installed:
        return {"removed": [], "failed": []}

    mscms = _mscms()
    removed = []
    failed = []
    remaining = []

    for rec in installed:
        name = rec.get("profile_name")
        luid = winlib.LUID(LowPart=int(rec.get("adapter_low", 0)), HighPart=int(rec.get("adapter_high", 0)))
        src_id = int(rec.get("source_id", 0))
        adv = bool(rec.get("advanced_color", False))
        ok = True
        if hasattr(mscms, "ColorProfileRemoveDisplayAssociation"):
            mscms.ColorProfileRemoveDisplayAssociation.argtypes = [
                wintypes.UINT, wintypes.LPCWSTR, winlib.LUID, wintypes.UINT, wintypes.BOOL
            ]
            mscms.ColorProfileRemoveDisplayAssociation.restype = ctypes.c_long
            hr = mscms.ColorProfileRemoveDisplayAssociation(
                WCS_PROFILE_MANAGEMENT_SCOPE_CURRENT_USER, name, luid, wintypes.UINT(src_id), adv
            )
            if hr != 0:
                ok = False
        if hasattr(mscms, "UninstallColorProfileW"):
            mscms.UninstallColorProfileW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.BOOL]
            mscms.UninstallColorProfileW.restype = wintypes.BOOL
            mscms.UninstallColorProfileW(None, name, True)

        if ok:
            removed.append(name)
        else:
            failed.append(name)
            remaining.append(rec)

    signals.update(mhc2_profiles=remaining if remaining else None)
    return {"removed": removed, "failed": failed}


__all__ = [
    "build_mhc2_tag",
    "build_paper_icc",
    "export_profile",
    "enumerate_display_targets",
    "install_and_associate",
    "reset_profiles",
]
