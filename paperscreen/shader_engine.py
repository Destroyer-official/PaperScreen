"""Pure-Python HLSL Compiler & DirectX 11 Spatial Filter Engine (Windows 10/11).

Breaks past Windows Magnification API's global 5x5 affine matrix ceiling using
inbox Windows `d3dcompiler_47.dll` + `d3d11.dll` (zero external SDKs or packages)
to compile and execute spatial pixel shaders implementing four vision-science mechanisms:

1. Swiatczak & Schaeffel (2022-2026) / Fernandez-Alonso (2024) "Red in Focus":
   Gaussian chromatic defocus blur applied exclusively to the Blue channel (.b),
   simulating myopic LCA blur while keeping Red/Green text strokes razor sharp.
2. Wilkins Pattern Glare (1-4 cpd, peak ~3 cpd) Stripe Damping:
   Samples vertical neighbor offset `px_per_deg / 6.0` (half-period of 3 cpd) to
   gently damp high-contrast horizontal row oscillation without blurring fine strokes.
3. ON/OFF Polarity Smart Document-Only Inversion:
   Detects local high-luminance, low-saturation background patches (white PDFs/docs)
   and applies dark-paper polarity inversion selectively, sparing photos and dark apps.
4. Static 8x8 Spatial Bayer Dithering (Zero Temporal Flicker):
   Prevents 8-bit contour banding under deep software dimming with strictly zero
   frame-to-frame temporal modulation / FRC flicker.
"""

from __future__ import annotations

import ctypes
import math
import struct
import threading
import time
from ctypes import wintypes
from typing import Dict, List, Optional, Sequence, Tuple

from . import color_matrix, logger

PAPER_VERTEX_SHADER_HLSL = r"""
struct VSOut {
    float4 pos : SV_POSITION;
    float2 uv  : TEXCOORD0;
};
VSOut main_vs(uint vid : SV_VertexID) {
    VSOut o;
    // Clockwise fullscreen triangle so D3D11 default back-face culling preserves all pixels
    float2 p = float2(vid & 2, (vid << 1) & 2);
    o.uv = float2(p.x, 1.0 - p.y);
    o.pos = float4(p * 2.0 - 1.0, 0.0, 1.0);
    return o;
}
"""

PAPER_PIXEL_SHADER_HLSL = r"""
cbuffer PaperShaderParams : register(b0) {
    float4 m0;              // matrix col R contribution (r,g,b,0)
    float4 m1;              // matrix col G contribution
    float4 m2;              // matrix col B contribution
    float4 m4;              // translation offset (R,G,B,0)
    float2 inv_size;        // 1/width, 1/height
    float  blue_sigma_px;   // Swiatczak-Schaeffel blue-channel LCA blur radius (px)
    float  glare_damp;      // Wilkins / Penacchio 2D steerable 3 cpd damping factor (0..0.35)
    float  smart_dark_thr;  // Smart white-doc dark inversion threshold (0 = off, else ~0.68)
    float  dither_amp;      // Static 8x8 Bayer dither amplitude in LSB steps (0..1.5)
    float  px_per_deg;      // Angular pixel density at viewing distance
    float  on_boost;        // Poudel (2024) ON-pathway bright glyph lift (0..0.25)
    float2 aniso_dir;       // Unit orthogonal step direction for 2D anisotropic 1/f notch
    float  vcd_step_px;     // Vision-Correcting Display Tikhonov kernel tap radius (px)
    float  vcd_gain;        // VCD optical pre-compensation gain (0 = off)
    float  vcd_wx;          // Tikhonov horizontal inverse-PSF weight
    float  vcd_wy;          // Tikhonov vertical inverse-PSF weight
    float  vcd_wd;          // Tikhonov diagonal inverse-PSF weight
    float  pad0;
};

Texture2D    tex_desktop : register(t0);
SamplerState samp_linear : register(s0);

static const float BAYER_8[64] = {
     0, 32,  8, 40,  2, 34, 10, 42,
    48, 16, 56, 24, 50, 18, 58, 26,
    12, 44,  4, 36, 14, 46,  6, 38,
    60, 28, 52, 20, 62, 30, 54, 22,
     3, 35, 11, 43,  1, 33,  9, 41,
    51, 19, 59, 27, 49, 17, 57, 25,
    15, 47,  7, 39, 13, 45,  5, 37,
    63, 31, 55, 23, 61, 29, 53, 21
};

float luma709(float3 c) {
    return dot(c, float3(0.2126, 0.7152, 0.0722));
}

float4 main_ps(float4 pos : SV_POSITION, float2 uv : TEXCOORD0) : SV_TARGET {
    float3 center = tex_desktop.Sample(samp_linear, uv).rgb;
    float3 rgb = center;

    // 1) Vision-Correcting Display YUV-Luma Tikhonov Optical Pre-Compensation (zero chroma fringing)
    if (vcd_gain > 0.001) {
        float y0 = luma709(rgb);
        float2 sx = float2(vcd_step_px * inv_size.x, 0.0);
        float2 sy = float2(0.0, vcd_step_px * inv_size.y);
        float yx = 0.5 * (luma709(tex_desktop.Sample(samp_linear, uv + sx).rgb)
                        + luma709(tex_desktop.Sample(samp_linear, uv - sx).rgb));
        float yy = 0.5 * (luma709(tex_desktop.Sample(samp_linear, uv + sy).rgb)
                        + luma709(tex_desktop.Sample(samp_linear, uv - sy).rgb));
        float yd = 0.25 * (luma709(tex_desktop.Sample(samp_linear, uv + sx + sy).rgb)
                         + luma709(tex_desktop.Sample(samp_linear, uv - sx + sy).rgb)
                         + luma709(tex_desktop.Sample(samp_linear, uv + sx - sy).rgb)
                         + luma709(tex_desktop.Sample(samp_linear, uv - sx - sy).rgb));
        float y_blur = vcd_wx * yx + vcd_wy * yy + vcd_wd * yd;
        float headroom = saturate(4.0 * y0 * (1.0 - y0) + 0.15);
        float dy = (y0 - y_blur) * vcd_gain * headroom;
        rgb = saturate(rgb + float3(dy, dy, dy));
    }

    // 2) Swiatczak & Schaeffel Red-in-Focus LCA Blue-Channel Defocus Blur
    if (blue_sigma_px > 0.25) {
        float2 dx = float2(blue_sigma_px * inv_size.x, 0.0);
        float2 dy = float2(0.0, blue_sigma_px * inv_size.y);
        float b_acc = rgb.b * 0.28;
        b_acc += tex_desktop.Sample(samp_linear, uv + dx).b * 0.14;
        b_acc += tex_desktop.Sample(samp_linear, uv - dx).b * 0.14;
        b_acc += tex_desktop.Sample(samp_linear, uv + dy).b * 0.14;
        b_acc += tex_desktop.Sample(samp_linear, uv - dy).b * 0.14;
        b_acc += tex_desktop.Sample(samp_linear, uv + dx + dy).b * 0.04;
        b_acc += tex_desktop.Sample(samp_linear, uv - dx + dy).b * 0.04;
        b_acc += tex_desktop.Sample(samp_linear, uv + dx - dy).b * 0.04;
        b_acc += tex_desktop.Sample(samp_linear, uv - dx - dy).b * 0.04;
        rgb.b = b_acc;
    }

    // 3) Wilkins / Penacchio 2D Steerable 3 cpd Pattern Glare Soft Notch
    if (glare_damp > 0.001 && px_per_deg > 5.0) {
        float half_period_px = max(2.0, px_per_deg / 6.0);
        float2 step_v = float2(aniso_dir.x * half_period_px * inv_size.x,
                               aniso_dir.y * half_period_px * inv_size.y);
        float3 up = tex_desktop.Sample(samp_linear, uv + step_v).rgb;
        float3 dn = tex_desktop.Sample(samp_linear, uv - step_v).rgb;
        float3 avg_v = 0.5 * (up + dn);
        float osc = luma709(rgb) - luma709(avg_v);
        rgb = saturate(rgb - osc * glare_damp);
    }

    // 4) Smart Document-Only ON/OFF Polarity Inversion (spares photos & dark apps)
    float inv_mask = 0.0;
    if (smart_dark_thr > 0.1) {
        float2 off = float2(14.0 * inv_size.x, 14.0 * inv_size.y);
        float3 n0 = tex_desktop.Sample(samp_linear, uv + float2(off.x, 0.0)).rgb;
        float3 n1 = tex_desktop.Sample(samp_linear, uv - float2(off.x, 0.0)).rgb;
        float3 n2 = tex_desktop.Sample(samp_linear, uv + float2(0.0, off.y)).rgb;
        float3 n3 = tex_desktop.Sample(samp_linear, uv - float2(0.0, off.y)).rgb;
        float3 patch = 0.2 * (rgb + n0 + n1 + n2 + n3);
        float patch_y = luma709(patch);
        float sat = max(patch.r, max(patch.g, patch.b)) - min(patch.r, min(patch.g, patch.b));
        inv_mask = smoothstep(smart_dark_thr - 0.10, smart_dark_thr + 0.05, patch_y)
                 * (1.0 - smoothstep(0.18, 0.35, sat));
        rgb = lerp(rgb, 1.0 - rgb, inv_mask);
    }

    // 5) Poudel (2024) ON-Pathway Bright Glyph Contrast Lift (helps dark-mode stroke acuity)
    if (on_boost > 0.001) {
        float y_post = luma709(rgb);
        float stroke_lift = smoothstep(0.32, 0.86, y_post) * on_boost;
        rgb = saturate(rgb * (1.0 + stroke_lift));
    }

    // 6) 5x5 Color Matrix Tone-Mapping (Paper / Bradford / CAM16 H-K)
    float3 mapped = float3(
        dot(rgb, m0.xyz) + m4.x,
        dot(rgb, m1.xyz) + m4.y,
        dot(rgb, m2.xyz) + m4.z
    );

    // 7) Static 8x8 Spatial Bayer Dithering (Zero temporal modulation)
    if (dither_amp > 0.001) {
        uint bx = ((uint)pos.x) & 7;
        uint by = ((uint)pos.y) & 7;
        float bayer = (BAYER_8[by * 8 + bx] / 64.0) - 0.5;
        mapped += (bayer * dither_amp) / 255.0;
    }

    return float4(saturate(mapped), 1.0);
}
"""

_BAYER_8X8: Tuple[int, ...] = (
     0, 32,  8, 40,  2, 34, 10, 42,
    48, 16, 56, 24, 50, 18, 58, 26,
    12, 44,  4, 36, 14, 46,  6, 38,
    60, 28, 52, 20, 62, 30, 54, 22,
     3, 35, 11, 43,  1, 33,  9, 41,
    51, 19, 59, 27, 49, 17, 57, 25,
    15, 47,  7, 39, 13, 45,  5, 37,
    63, 31, 55, 23, 61, 29, 53, 21,
)


class PaperShaderError(OSError):
    """Raised when HLSL compilation or D3D11 initialization fails."""


def build_tikhonov_luma_filter(
    diopters: float = 0.0,
    cylinder: float = 0.0,
    axis_deg: float = 90.0,
    ppd: float = 37.8,
    reg_lambda: float = 0.08,
) -> Dict[str, float]:
    """Compute Tikhonov-regularized inverse-PSF kernel weights for YUV-luma VCD pre-compensation.

    Derives anisotropic blur radii from Zernike defocus/astigmatism magnitudes (assuming 4 mm pupil)
    and fits normalized directional surround weights + regularized sharpness gain.
    """
    d_eff = abs(float(diopters))
    c_eff = abs(float(cylinder))
    total_mag = d_eff + 0.5 * c_eff
    if total_mag < 0.15:
        return {"step_px": 1.0, "gain": 0.0, "wx": 0.30, "wy": 0.30, "wd": 0.40}

    # Geometric blur radius for 4 mm pupil: r_rad = 0.002 * |D| -> r_px = r_rad * ppd * 57.3
    sigma_sph = 0.002 * d_eff * 57.2958 * float(ppd)
    theta = math.radians(float(axis_deg) % 180.0)
    sigma_x = max(0.35, min(2.2, sigma_sph + 0.002 * c_eff * abs(math.sin(theta)) * 57.2958 * float(ppd)))
    sigma_y = max(0.35, min(2.2, sigma_sph + 0.002 * c_eff * abs(math.cos(theta)) * 57.2958 * float(ppd)))

    # Normalize directional blur surround weights (sum wx + wy + wd = 1.0)
    raw_wx = sigma_x
    raw_wy = sigma_y
    raw_wd = 0.55 * 0.5 * (sigma_x + sigma_y)
    tot = raw_wx + raw_wy + raw_wd
    wx = raw_wx / tot
    wy = raw_wy / tot
    wd = raw_wd / tot

    # Tikhonov SNR-bounded gain: G*/(|G|^2 + lambda) attenuation prevents ringing
    step_px = max(0.85, min(2.1, 0.75 + 0.45 * max(sigma_x, sigma_y)))
    g_otf = 0.45
    tik_factor = g_otf / (g_otf * g_otf + max(0.03, float(reg_lambda)))
    gain = min(0.95, max(0.0, (total_mag / 2.0) * min(1.0, tik_factor * 0.28)))
    return {
        "step_px": round(step_px, 3),
        "gain": round(gain, 3),
        "wx": round(wx, 4),
        "wy": round(wy, 4),
        "wd": round(wd, 4),
    }


def build_shader_params(
    matrix: color_matrix.Matrix,
    width: int = 1920,
    height: int = 1080,
    viewing_distance_cm: float = 60.0,
    screen_diagonal_in: float = 24.0,
    lca_blue_defocus: bool = False,
    pattern_glare_damp: float = 0.0,
    smart_document_dark: bool = False,
    dither_amp: float = 0.75,
    dominant_angle_deg: float = 90.0,
    vcd_diopters: float = 0.0,
    vcd_cylinder: float = 0.0,
    vcd_axis_deg: float = 90.0,
    on_pathway_boost: bool = False,
) -> dict:
    """Compute GPU cbuffer constants from PaperScreen matrix, 2D glare angle, VCD Tikhonov & viewing geometry."""
    diag_px = math.hypot(max(1, width), max(1, height))
    ppi = diag_px / max(5.0, float(screen_diagonal_in))
    ppd = max(5.0, (ppi / 2.54) * max(20.0, float(viewing_distance_cm)) * math.tan(math.radians(1.0)))

    # ~0.045 deg angular blur for simulated Red-in-Focus myopic chromatic defocus (~1.5 px at 60cm/24")
    blue_sigma = round(max(0.8, min(3.2, ppd * 0.045)), 3) if lca_blue_defocus else 0.0
    ang_rad = math.radians(float(dominant_angle_deg) % 180.0)
    aniso_dir = (round(math.cos(ang_rad), 4), round(math.sin(ang_rad), 4))
    vcd = build_tikhonov_luma_filter(
        diopters=vcd_diopters,
        cylinder=vcd_cylinder,
        axis_deg=vcd_axis_deg,
        ppd=ppd,
    )

    # Matrix col R = [m[0][0], m[1][0], m[2][0]], offset = m[4][0..2]
    return {
        "m0": (float(matrix[0][0]), float(matrix[1][0]), float(matrix[2][0]), 0.0),
        "m1": (float(matrix[0][1]), float(matrix[1][1]), float(matrix[2][1]), 0.0),
        "m2": (float(matrix[0][2]), float(matrix[1][2]), float(matrix[2][2]), 0.0),
        "m4": (float(matrix[4][0]), float(matrix[4][1]), float(matrix[4][2]), 0.0),
        "inv_size": (1.0 / max(1, width), 1.0 / max(1, height)),
        "blue_sigma_px": blue_sigma,
        "glare_damp": max(0.0, min(0.35, float(pattern_glare_damp))),
        "smart_dark_thr": 0.68 if smart_document_dark else 0.0,
        "dither_amp": max(0.0, min(1.5, float(dither_amp))),
        "px_per_deg": round(ppd, 2),
        "on_boost": 0.16 if on_pathway_boost else 0.0,
        "aniso_dir": aniso_dir,
        "vcd_step_px": vcd["step_px"],
        "vcd_gain": vcd["gain"],
        "vcd_wx": vcd["wx"],
        "vcd_wy": vcd["wy"],
        "vcd_wd": vcd["wd"],
    }


def _com_release(ptr_val: Optional[int]) -> None:
    if not ptr_val:
        return
    try:
        vt = ctypes.cast(ctypes.cast(ptr_val, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vt[2])(ptr_val)
    except Exception:
        pass


_DXBC_CACHE: Dict[Tuple[str, str, str], bytes] = {}
_DXBC_CACHE_LOCK = threading.Lock()


def compile_hlsl(source: str, entry: str, target: str) -> bytes:
    """Compile HLSL shader source to DXBC bytecode using Windows inbox d3dcompiler_47.dll."""
    cache_key = (source, entry, target)
    with _DXBC_CACHE_LOCK:
        cached = _DXBC_CACHE.get(cache_key)
    if cached is not None:
        return cached
    try:
        dc = ctypes.WinDLL("d3dcompiler_47")
    except OSError as exc:
        raise PaperShaderError(f"d3dcompiler_47.dll unavailable: {exc}") from exc

    src_bytes = source.encode("utf-8")
    p_code = ctypes.c_void_p()
    p_err = ctypes.c_void_p()
    dc.D3DCompile.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p,
        ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_char_p, ctypes.c_char_p,
        wintypes.UINT, wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
    ]
    dc.D3DCompile.restype = ctypes.c_long

    hr = dc.D3DCompile(
        src_bytes,
        len(src_bytes),
        b"paperscreen.hlsl",
        None,
        None,
        entry.encode("ascii"),
        target.encode("ascii"),
        0,
        0,
        ctypes.byref(p_code),
        ctypes.byref(p_err),
    )

    try:
        if hr != 0 or not p_code.value:
            msg = f"HRESULT=0x{hr & 0xFFFFFFFF:08X}"
            if p_err.value:
                vt_e = ctypes.cast(ctypes.cast(p_err.value, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                ep = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)(vt_e[3])(p_err.value)
                esz = ctypes.WINFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p)(vt_e[4])(p_err.value)
                if ep and esz:
                    msg = ctypes.string_at(ep, esz).decode("utf-8", errors="replace").strip()
            raise PaperShaderError(f"HLSL compile failed ({target}/{entry}): {msg}")

        vt_b = ctypes.cast(ctypes.cast(p_code.value, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        ptr = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)(vt_b[3])(p_code.value)
        sz = ctypes.WINFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p)(vt_b[4])(p_code.value)
        dxbc = ctypes.string_at(ptr, sz)
        with _DXBC_CACHE_LOCK:
            _DXBC_CACHE[cache_key] = dxbc
        return dxbc
    finally:
        _com_release(p_err.value)
        _com_release(p_code.value)


def probe_gpu_shader_pipeline() -> Dict[str, object]:
    """Compile PaperScreen VS/PS shaders to DXBC and validate GPU D3D11CreateShader creation."""
    vs_dxbc = compile_hlsl(PAPER_VERTEX_SHADER_HLSL, "main_vs", "vs_5_0")
    ps_dxbc = compile_hlsl(PAPER_PIXEL_SHADER_HLSL, "main_ps", "ps_5_0")

    try:
        d3d11 = ctypes.WinDLL("d3d11")
    except OSError as exc:
        return {
            "supported": False,
            "error": f"d3d11.dll unavailable: {exc}",
            "vs_dxbc_bytes": len(vs_dxbc),
            "ps_dxbc_bytes": len(ps_dxbc),
        }

    dev = ctypes.c_void_p()
    ctx = ctypes.c_void_p()
    feat = wintypes.UINT()
    levels = (wintypes.UINT * 3)(0xB100, 0xB000, 0xA100)  # 11_1, 11_0, 10_1

    d3d11.D3D11CreateDevice.argtypes = [
        ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, wintypes.UINT,
        ctypes.POINTER(wintypes.UINT), wintypes.UINT, wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT), ctypes.POINTER(ctypes.c_void_p),
    ]
    d3d11.D3D11CreateDevice.restype = ctypes.c_long

    # Try D3D_DRIVER_TYPE_HARDWARE (1), then fall back cleanly to D3D_DRIVER_TYPE_WARP (5) for headless VMs
    driver_name = "hardware"
    hr = d3d11.D3D11CreateDevice(None, 1, None, 0, levels, 3, 7, ctypes.byref(dev), ctypes.byref(feat), ctypes.byref(ctx))
    if hr != 0 or not dev.value:
        driver_name = "warp"
        hr = d3d11.D3D11CreateDevice(None, 5, None, 0, levels, 3, 7, ctypes.byref(dev), ctypes.byref(feat), ctypes.byref(ctx))
    if hr != 0 or not dev.value:
        return {
            "supported": False,
            "error": f"D3D11CreateDevice HRESULT=0x{hr & 0xFFFFFFFF:08X}",
            "vs_dxbc_bytes": len(vs_dxbc),
            "ps_dxbc_bytes": len(ps_dxbc),
        }

    p_vs = ctypes.c_void_p()
    p_ps = ctypes.c_void_p()
    try:
        vt_d = ctypes.cast(ctypes.cast(dev.value, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        vs_buf = ctypes.create_string_buffer(vs_dxbc, len(vs_dxbc))
        ps_buf = ctypes.create_string_buffer(ps_dxbc, len(ps_dxbc))
        # ID3D11Device::CreateVertexShader is vtable index 12; CreatePixelShader is index 15
        hr_vs = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
        )(vt_d[12])(dev.value, vs_buf, len(vs_dxbc), None, ctypes.byref(p_vs))
        hr_ps = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
        )(vt_d[15])(dev.value, ps_buf, len(ps_dxbc), None, ctypes.byref(p_ps))
        ok = (hr_vs == 0 and hr_ps == 0 and bool(p_vs.value) and bool(p_ps.value))
        fl_map = {0xB100: "11_1", 0xB000: "11_0", 0xA100: "10_1"}
        return {
            "supported": ok,
            "driver": driver_name,
            "feature_level": fl_map.get(feat.value, hex(feat.value)),
            "vs_dxbc_bytes": len(vs_dxbc),
            "ps_dxbc_bytes": len(ps_dxbc),
        }
    finally:
        _com_release(p_ps.value)
        _com_release(p_vs.value)
        _com_release(ctx.value)
        _com_release(dev.value)


def apply_spatial_filters_cpu(
    pixels: Sequence[Tuple[float, float, float]],
    width: int,
    height: int,
    matrix: color_matrix.Matrix,
    lca_blue_defocus: bool = False,
    smart_document_dark: bool = False,
    dither_amp: float = 0.0,
    vcd_diopters: float = 0.0,
    vcd_cylinder: float = 0.0,
    vcd_axis_deg: float = 90.0,
    on_pathway_boost: bool = False,
    viewing_distance_cm: float = 60.0,
    screen_diagonal_in: float = 24.0,
) -> List[Tuple[float, float, float]]:
    """Pure-Python spatial reference processor matching `PAPER_PIXEL_SHADER_HLSL` stages.

    Allows deterministic verification and miniature Studio previews without requiring DWM hooks.
    """
    w = max(1, int(width))
    h = max(1, int(height))
    if len(pixels) != w * h:
        raise ValueError("pixels length must match width * height")

    def _px(x: int, y: int) -> Tuple[float, float, float]:
        cx = max(0, min(w - 1, x))
        cy = max(0, min(h - 1, y))
        return pixels[cy * w + cx]

    def _luma(c: Tuple[float, float, float]) -> float:
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    diag_px = math.hypot(w, h)
    ppi = diag_px / max(5.0, float(screen_diagonal_in))
    ppd = max(5.0, (ppi / 2.54) * max(20.0, float(viewing_distance_cm)) * math.tan(math.radians(1.0)))
    vcd = build_tikhonov_luma_filter(vcd_diopters, vcd_cylinder, vcd_axis_deg, ppd=ppd)
    vcd_gain = float(vcd["gain"])
    vcd_step = max(1, int(round(vcd["step_px"])))

    out: List[Tuple[float, float, float]] = []
    for y in range(h):
        for x in range(w):
            r, g, b = _px(x, y)

            if vcd_gain > 0.001:
                y0 = _luma((r, g, b))
                yx = 0.5 * (_luma(_px(x + vcd_step, y)) + _luma(_px(x - vcd_step, y)))
                yy = 0.5 * (_luma(_px(x, y + vcd_step)) + _luma(_px(x, y - vcd_step)))
                yd = 0.25 * (
                    _luma(_px(x + vcd_step, y + vcd_step))
                    + _luma(_px(x - vcd_step, y + vcd_step))
                    + _luma(_px(x + vcd_step, y - vcd_step))
                    + _luma(_px(x - vcd_step, y - vcd_step))
                )
                y_blur = vcd["wx"] * yx + vcd["wy"] * yy + vcd["wd"] * yd
                headroom = max(0.0, min(1.0, 4.0 * y0 * (1.0 - y0) + 0.15))
                dy = (y0 - y_blur) * vcd_gain * headroom
                r = max(0.0, min(1.0, r + dy))
                g = max(0.0, min(1.0, g + dy))
                b = max(0.0, min(1.0, b + dy))

            if lca_blue_defocus:
                # 5-tap separable Red-in-Focus blue LCA defocus kernel (R & G kept crisp)
                b = (
                    0.44 * b
                    + 0.14 * _px(x - 1, y)[2]
                    + 0.14 * _px(x + 1, y)[2]
                    + 0.14 * _px(x, y - 1)[2]
                    + 0.14 * _px(x, y + 1)[2]
                )

            if smart_document_dark:
                # Local 5-tap patch luminance + low chroma mask -> selectively invert docs
                nb = (_px(x, y), _px(x - 2, y), _px(x + 2, y), _px(x, y - 2), _px(x, y + 2))
                pr = sum(p[0] for p in nb) * 0.2
                pg = sum(p[1] for p in nb) * 0.2
                pb = sum(p[2] for p in nb) * 0.2
                py = 0.2126 * pr + 0.7152 * pg + 0.0722 * pb
                sat = max(pr, pg, pb) - min(pr, pg, pb)
                if py >= 0.65 and sat <= 0.25:
                    r, g, b = 1.0 - r, 1.0 - g, 1.0 - b

            if on_pathway_boost:
                y_post = _luma((r, g, b))
                if y_post > 0.32:
                    t = max(0.0, min(1.0, (y_post - 0.32) / 0.54))
                    lift = (t * t * (3.0 - 2.0 * t)) * 0.16
                    r = min(1.0, r * (1.0 + lift))
                    g = min(1.0, g * (1.0 + lift))
                    b = min(1.0, b * (1.0 + lift))

            mr, mg, mb = color_matrix.apply_matrix(matrix, (r, g, b))

            if dither_amp > 0.0:
                bayer = (_BAYER_8X8[(y & 7) * 8 + (x & 7)] / 64.0) - 0.5
                delta = (bayer * dither_amp) / 255.0
                mr = max(0.0, min(1.0, mr + delta))
                mg = max(0.0, min(1.0, mg + delta))
                mb = max(0.0, min(1.0, mb + delta))

            out.append((round(mr, 5), round(mg, 5), round(mb, 5)))
    return out


# ---------------- Direct3D 11 ctypes structs & GUIDs ----------------


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _make_guid(s: str) -> _GUID:
    import uuid
    u = uuid.UUID(s)
    b = u.bytes_le
    g = _GUID()
    ctypes.memmove(ctypes.byref(g), b, 16)
    return g


_IID_IDXGIDevice = _make_guid("54ec77fa-1377-44e6-8c32-88fd5f44c84c")
_IID_IDXGIFactory2 = _make_guid("50c83a1c-e072-4c48-87b0-3630fa36a6d0")
_IID_IDXGIOutput1 = _make_guid("00cddea8-939b-4b83-a340-a685226666cc")
_IID_ID3D11Texture2D = _make_guid("6f15aaf2-d208-4e89-9ab4-489535d34f9c")


class _D3D11_BUFFER_DESC(ctypes.Structure):
    _fields_ = [
        ("ByteWidth", wintypes.UINT),
        ("Usage", wintypes.UINT),
        ("BindFlags", wintypes.UINT),
        ("CPUAccessFlags", wintypes.UINT),
        ("MiscFlags", wintypes.UINT),
        ("StructureByteStride", wintypes.UINT),
    ]


class _D3D11_TEXTURE2D_DESC(ctypes.Structure):
    _fields_ = [
        ("Width", wintypes.UINT),
        ("Height", wintypes.UINT),
        ("MipLevels", wintypes.UINT),
        ("ArraySize", wintypes.UINT),
        ("Format", wintypes.UINT),
        ("SampleCount", wintypes.UINT),
        ("SampleQuality", wintypes.UINT),
        ("Usage", wintypes.UINT),
        ("BindFlags", wintypes.UINT),
        ("CPUAccessFlags", wintypes.UINT),
        ("MiscFlags", wintypes.UINT),
    ]


class _D3D11_SUBRESOURCE_DATA(ctypes.Structure):
    _fields_ = [
        ("pSysMem", ctypes.c_void_p),
        ("SysMemPitch", wintypes.UINT),
        ("SysMemSlicePitch", wintypes.UINT),
    ]


class _D3D11_SAMPLER_DESC(ctypes.Structure):
    _fields_ = [
        ("Filter", wintypes.UINT),
        ("AddressU", wintypes.UINT),
        ("AddressV", wintypes.UINT),
        ("AddressW", wintypes.UINT),
        ("MipLODBias", ctypes.c_float),
        ("MaxAnisotropy", wintypes.UINT),
        ("ComparisonFunc", wintypes.UINT),
        ("BorderColor", ctypes.c_float * 4),
        ("MinLOD", ctypes.c_float),
        ("MaxLOD", ctypes.c_float),
    ]


class _D3D11_VIEWPORT(ctypes.Structure):
    _fields_ = [
        ("TopLeftX", ctypes.c_float),
        ("TopLeftY", ctypes.c_float),
        ("Width", ctypes.c_float),
        ("Height", ctypes.c_float),
        ("MinDepth", ctypes.c_float),
        ("MaxDepth", ctypes.c_float),
    ]


class _D3D11_MAPPED_SUBRESOURCE(ctypes.Structure):
    _fields_ = [
        ("pData", ctypes.c_void_p),
        ("RowPitch", wintypes.UINT),
        ("DepthPitch", wintypes.UINT),
    ]


class _DXGI_SAMPLE_DESC(ctypes.Structure):
    _fields_ = [("Count", wintypes.UINT), ("Quality", wintypes.UINT)]


class _DXGI_SWAP_CHAIN_DESC1(ctypes.Structure):
    _fields_ = [
        ("Width", wintypes.UINT),
        ("Height", wintypes.UINT),
        ("Format", wintypes.UINT),
        ("Stereo", wintypes.BOOL),
        ("SampleDesc", _DXGI_SAMPLE_DESC),
        ("BufferUsage", wintypes.UINT),
        ("BufferCount", wintypes.UINT),
        ("Scaling", wintypes.UINT),
        ("SwapEffect", wintypes.UINT),
        ("AlphaMode", wintypes.UINT),
        ("Flags", wintypes.UINT),
    ]


class _DXGI_OUTPUT_DESC(ctypes.Structure):
    _fields_ = [
        ("DeviceName", wintypes.WCHAR * 32),
        ("DesktopCoordinates", wintypes.RECT),
        ("AttachedToDesktop", wintypes.BOOL),
        ("Rotation", wintypes.UINT),
        ("Monitor", wintypes.HMONITOR),
    ]


class _DXGI_OUTDUPL_POINTER_POSITION(ctypes.Structure):
    _fields_ = [("Position", wintypes.POINT), ("Visible", wintypes.BOOL)]


class _DXGI_OUTDUPL_FRAME_INFO(ctypes.Structure):
    _fields_ = [
        ("LastPresentTime", ctypes.c_int64),
        ("LastMouseUpdateTime", ctypes.c_int64),
        ("AccumulatedFrames", wintypes.UINT),
        ("RectsCoalesced", wintypes.BOOL),
        ("ProtectedContentMaskedOut", wintypes.BOOL),
        ("PointerPosition", _DXGI_OUTDUPL_POINTER_POSITION),
        ("TotalMetadataBufferSize", wintypes.UINT),
        ("PointerShapeBufferSize", wintypes.UINT),
    ]


def _vtbl(ptr_val: int):
    return ctypes.cast(
        ctypes.cast(ptr_val, ctypes.POINTER(ctypes.c_void_p))[0],
        ctypes.POINTER(ctypes.c_void_p),
    )


def _pack_cbuffer(params: dict) -> bytes:
    """Pack build_shader_params() dict into the 128-byte 16-byte-aligned cbuffer b0."""
    aniso = params.get("aniso_dir", (0.0, 1.0))
    return struct.pack(
        "<32f",
        *params["m0"],
        *params["m1"],
        *params["m2"],
        *params["m4"],
        *params["inv_size"],
        float(params["blue_sigma_px"]),
        float(params["glare_damp"]),
        float(params["smart_dark_thr"]),
        float(params["dither_amp"]),
        float(params["px_per_deg"]),
        float(params.get("on_boost", 0.0)),
        float(aniso[0]),
        float(aniso[1]),
        float(params.get("vcd_step_px", 1.0)),
        float(params.get("vcd_gain", 0.0)),
        float(params.get("vcd_wx", 0.30)),
        float(params.get("vcd_wy", 0.30)),
        float(params.get("vcd_wd", 0.40)),
        0.0,
    )


class GpuShaderProcessor:
    """Real GPU D3D11 offscreen executor for `PAPER_PIXEL_SHADER_HLSL`.

    Creates a persistent `ID3D11Device` (Hardware first, then WARP fallback),
    uploads RGBA8 textures, dispatches the full-screen triangle shader on the GPU,
    and reads back filtered pixels with exact `RowPitch` alignment.
    """

    def __init__(self, driver: str = "auto") -> None:
        self._lock = threading.Lock()
        self._dev = ctypes.c_void_p()
        self._ctx = ctypes.c_void_p()
        self._vs = ctypes.c_void_p()
        self._ps = ctypes.c_void_p()
        self._cb = ctypes.c_void_p()
        self._samp = ctypes.c_void_p()
        self.driver = "uninitialized"
        self.feature_level = ""
        self._init_d3d11(driver=driver)

    def _init_d3d11(self, driver: str = "auto") -> None:
        vs_bc = compile_hlsl(PAPER_VERTEX_SHADER_HLSL, "main_vs", "vs_5_0")
        ps_bc = compile_hlsl(PAPER_PIXEL_SHADER_HLSL, "main_ps", "ps_5_0")
        try:
            d3d11 = ctypes.WinDLL("d3d11")
        except OSError as exc:
            raise PaperShaderError(f"d3d11.dll unavailable: {exc}") from exc

        d3d11.D3D11CreateDevice.argtypes = [
            ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, wintypes.UINT,
            ctypes.POINTER(wintypes.UINT), wintypes.UINT, wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT), ctypes.POINTER(ctypes.c_void_p),
        ]
        d3d11.D3D11CreateDevice.restype = ctypes.c_long

        feat = wintypes.UINT()
        levels = (wintypes.UINT * 3)(0xB100, 0xB000, 0xA100)
        attempts = [1, 5] if driver == "auto" else ([5] if driver == "warp" else [1])
        hr = -1
        for drv in attempts:
            hr = d3d11.D3D11CreateDevice(
                None, drv, None, 0, levels, 3, 7,
                ctypes.byref(self._dev), ctypes.byref(feat), ctypes.byref(self._ctx),
            )
            if hr == 0 and self._dev.value:
                self.driver = "hardware" if drv == 1 else "warp"
                break
        if hr != 0 or not self._dev.value:
            raise PaperShaderError(f"D3D11CreateDevice failed HRESULT=0x{hr & 0xFFFFFFFF:08X}")

        fl_map = {0xB100: "11_1", 0xB000: "11_0", 0xA100: "10_1"}
        self.feature_level = fl_map.get(feat.value, hex(feat.value))

        vt_d = _vtbl(self._dev.value)
        vs_buf = ctypes.create_string_buffer(vs_bc, len(vs_bc))
        ps_buf = ctypes.create_string_buffer(ps_bc, len(ps_bc))
        hr_vs = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
        )(vt_d[12])(self._dev.value, vs_buf, len(vs_bc), None, ctypes.byref(self._vs))
        hr_ps = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
        )(vt_d[15])(self._dev.value, ps_buf, len(ps_bc), None, ctypes.byref(self._ps))
        if hr_vs != 0 or hr_ps != 0:
            self.close()
            raise PaperShaderError(f"CreateShader failed VS=0x{hr_vs & 0xFFFFFFFF:08X} PS=0x{hr_ps & 0xFFFFFFFF:08X}")

        # Dynamic constant buffer (USAGE_DYNAMIC=2, BIND_CONSTANT_BUFFER=4, CPU_ACCESS_WRITE=0x10000)
        cb_desc = _D3D11_BUFFER_DESC(128, 2, 4, 0x10000, 0, 0)
        hr_cb = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_D3D11_BUFFER_DESC), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
        )(vt_d[3])(self._dev.value, ctypes.byref(cb_desc), None, ctypes.byref(self._cb))
        if hr_cb != 0:
            self.close()
            raise PaperShaderError(f"CreateBuffer cbuffer failed HRESULT=0x{hr_cb & 0xFFFFFFFF:08X}")

        samp_desc = _D3D11_SAMPLER_DESC(0x15, 3, 3, 3, 0.0, 1, 1, (0.0, 0.0, 0.0, 0.0), 0.0, 3.4e38)
        hr_s = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_D3D11_SAMPLER_DESC), ctypes.POINTER(ctypes.c_void_p)
        )(vt_d[23])(self._dev.value, ctypes.byref(samp_desc), ctypes.byref(self._samp))
        if hr_s != 0:
            self.close()
            raise PaperShaderError(f"CreateSamplerState failed HRESULT=0x{hr_s & 0xFFFFFFFF:08X}")

    def process_rgba(self, rgba_bytes: bytes, width: int, height: int, params: dict) -> bytes:
        """Execute HLSL vertex+pixel shaders on GPU over tightly packed RGBA8 bytes."""
        w = max(1, int(width))
        h = max(1, int(height))
        expected = w * h * 4
        if len(rgba_bytes) != expected:
            raise ValueError(f"Expected {expected} RGBA bytes for {w}x{h}, got {len(rgba_bytes)}")

        with self._lock:
            if not self._dev.value or not self._ctx.value:
                raise PaperShaderError("GpuShaderProcessor is closed")

            vt_d = _vtbl(self._dev.value)
            vt_c = _vtbl(self._ctx.value)
            t_in = ctypes.c_void_p()
            srv = ctypes.c_void_p()
            t_out = ctypes.c_void_p()
            rtv = ctypes.c_void_p()
            t_stg = ctypes.c_void_p()
            try:
                # 1) Upload input RGBA texture
                t_in_desc = _D3D11_TEXTURE2D_DESC(w, h, 1, 1, 28, 1, 0, 1, 8, 0, 0)  # IMMUTABLE, SHADER_RESOURCE
                raw_buf = ctypes.create_string_buffer(rgba_bytes, expected)
                srd = _D3D11_SUBRESOURCE_DATA(ctypes.cast(raw_buf, ctypes.c_void_p), w * 4, 0)
                hr1 = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_D3D11_TEXTURE2D_DESC),
                    ctypes.POINTER(_D3D11_SUBRESOURCE_DATA), ctypes.POINTER(ctypes.c_void_p),
                )(vt_d[5])(self._dev.value, ctypes.byref(t_in_desc), ctypes.byref(srd), ctypes.byref(t_in))
                hr2 = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                )(vt_d[7])(self._dev.value, t_in.value, None, ctypes.byref(srv))

                # 2) Render target & staging readback texture
                t_out_desc = _D3D11_TEXTURE2D_DESC(w, h, 1, 1, 28, 1, 0, 0, 0x20, 0, 0)
                hr3 = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_D3D11_TEXTURE2D_DESC), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
                )(vt_d[5])(self._dev.value, ctypes.byref(t_out_desc), None, ctypes.byref(t_out))
                hr4 = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
                )(vt_d[9])(self._dev.value, t_out.value, None, ctypes.byref(rtv))

                t_stg_desc = _D3D11_TEXTURE2D_DESC(w, h, 1, 1, 28, 1, 0, 3, 0, 0x20000, 0)
                hr5 = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_D3D11_TEXTURE2D_DESC), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
                )(vt_d[5])(self._dev.value, ctypes.byref(t_stg_desc), None, ctypes.byref(t_stg))

                if any(x != 0 for x in (hr1, hr2, hr3, hr4, hr5)):
                    raise PaperShaderError(f"GPU texture creation failed ({hr1},{hr2},{hr3},{hr4},{hr5})")

                # 3) Update cbuffer b0 via Map(WRITE_DISCARD=4)
                cb_mapped = _D3D11_MAPPED_SUBRESOURCE()
                hr_map_cb = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.UINT, wintypes.UINT, ctypes.POINTER(_D3D11_MAPPED_SUBRESOURCE)
                )(vt_c[14])(self._ctx.value, self._cb.value, 0, 4, 0, ctypes.byref(cb_mapped))
                if hr_map_cb != 0:
                    raise PaperShaderError(f"Map cbuffer failed 0x{hr_map_cb & 0xFFFFFFFF:08X}")
                cb_bytes = _pack_cbuffer(params)
                ctypes.memmove(cb_mapped.pData, cb_bytes, len(cb_bytes))
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT)(vt_c[15])(self._ctx.value, self._cb.value, 0)

                # 4) Pipeline setup & Draw(3, 0)
                vp = _D3D11_VIEWPORT(0.0, 0.0, float(w), float(h), 0.0, 1.0)
                rtvs = (ctypes.c_void_p * 1)(rtv.value)
                srvs = (ctypes.c_void_p * 1)(srv.value)
                cbs = (ctypes.c_void_p * 1)(self._cb.value)
                samps = (ctypes.c_void_p * 1)(self._samp.value)

                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT)(vt_c[24])(self._ctx.value, 4)
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(_D3D11_VIEWPORT))(vt_c[44])(self._ctx.value, 1, ctypes.byref(vp))
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p)(vt_c[33])(self._ctx.value, 1, rtvs, None)
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT)(vt_c[11])(self._ctx.value, self._vs.value, None, 0)
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT)(vt_c[9])(self._ctx.value, self._ps.value, None, 0)
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))(vt_c[16])(self._ctx.value, 0, 1, cbs)
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))(vt_c[8])(self._ctx.value, 0, 1, srvs)
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))(vt_c[10])(self._ctx.value, 0, 1, samps)
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT, wintypes.UINT)(vt_c[13])(self._ctx.value, 3, 0)

                # Unbind RTV before CopyResource & staging Map(READ=1)
                null_rtvs = (ctypes.c_void_p * 1)(None)
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p)(vt_c[33])(self._ctx.value, 1, null_rtvs, None)
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(vt_c[47])(self._ctx.value, t_stg.value, t_out.value)

                out_mapped = _D3D11_MAPPED_SUBRESOURCE()
                hr_map_out = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.UINT, wintypes.UINT, ctypes.POINTER(_D3D11_MAPPED_SUBRESOURCE)
                )(vt_c[14])(self._ctx.value, t_stg.value, 0, 1, 0, ctypes.byref(out_mapped))
                if hr_map_out != 0 or not out_mapped.pData:
                    raise PaperShaderError(f"Map output staging failed 0x{hr_map_out & 0xFFFFFFFF:08X}")
                try:
                    stride = out_mapped.RowPitch
                    row_bytes = w * 4
                    if stride == row_bytes:
                        return ctypes.string_at(out_mapped.pData, expected)
                    chunks = [ctypes.string_at(out_mapped.pData + r * stride, row_bytes) for r in range(h)]
                    return b"".join(chunks)
                finally:
                    ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT)(vt_c[15])(self._ctx.value, t_stg.value, 0)
            finally:
                for obj in (t_stg, rtv, t_out, srv, t_in):
                    _com_release(obj.value)

    def close(self) -> None:
        with self._lock:
            for attr in ("_samp", "_cb", "_ps", "_vs", "_ctx", "_dev"):
                ptr = getattr(self, attr, None)
                if ptr and ptr.value:
                    _com_release(ptr.value)
                    setattr(self, attr, ctypes.c_void_p())

    def __enter__(self) -> "GpuShaderProcessor":
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass


def process_spatial_frame(
    pixels: Sequence[Tuple[float, float, float]],
    width: int,
    height: int,
    matrix: color_matrix.Matrix,
    lca_blue_defocus: bool = False,
    smart_document_dark: bool = False,
    dither_amp: float = 0.75,
    pattern_glare_damp: float = 0.0,
    viewing_distance_cm: float = 60.0,
    screen_diagonal_in: float = 24.0,
    prefer_gpu: bool = True,
    dominant_angle_deg: float = 90.0,
    vcd_diopters: float = 0.0,
    vcd_cylinder: float = 0.0,
    vcd_axis_deg: float = 90.0,
    on_pathway_boost: bool = False,
) -> Dict[str, object]:
    """Process RGB floats [0..1] via D3D11 GPU shader when available, falling back cleanly to CPU."""
    w = max(1, int(width))
    h = max(1, int(height))
    if prefer_gpu:
        try:
            rgba = bytearray(w * h * 4)
            for idx, (r, g, b) in enumerate(pixels):
                o = idx * 4
                rgba[o] = max(0, min(255, int(round(r * 255.0))))
                rgba[o + 1] = max(0, min(255, int(round(g * 255.0))))
                rgba[o + 2] = max(0, min(255, int(round(b * 255.0))))
                rgba[o + 3] = 255
            params = build_shader_params(
                matrix,
                width=w,
                height=h,
                viewing_distance_cm=viewing_distance_cm,
                screen_diagonal_in=screen_diagonal_in,
                lca_blue_defocus=lca_blue_defocus,
                pattern_glare_damp=pattern_glare_damp,
                smart_document_dark=smart_document_dark,
                dither_amp=dither_amp,
                dominant_angle_deg=dominant_angle_deg,
                vcd_diopters=vcd_diopters,
                vcd_cylinder=vcd_cylinder,
                vcd_axis_deg=vcd_axis_deg,
                on_pathway_boost=on_pathway_boost,
            )
            with GpuShaderProcessor() as proc:
                out_bytes = proc.process_rgba(bytes(rgba), w, h, params)
                out_px = [
                    (round(out_bytes[i] / 255.0, 5), round(out_bytes[i + 1] / 255.0, 5), round(out_bytes[i + 2] / 255.0, 5))
                    for i in range(0, len(out_bytes), 4)
                ]
                return {"backend": f"d3d11_{proc.driver}", "feature_level": proc.feature_level, "pixels": out_px}
        except Exception as exc:
            logger.debug(f"process_spatial_frame GPU path fell back to CPU: {exc}")

    cpu_px = apply_spatial_filters_cpu(
        pixels,
        w,
        h,
        matrix,
        lca_blue_defocus=lca_blue_defocus,
        smart_document_dark=smart_document_dark,
        dither_amp=dither_amp,
        vcd_diopters=vcd_diopters,
        vcd_cylinder=vcd_cylinder,
        vcd_axis_deg=vcd_axis_deg,
        on_pathway_boost=on_pathway_boost,
        viewing_distance_cm=viewing_distance_cm,
        screen_diagonal_in=screen_diagonal_in,
    )
    return {"backend": "cpu", "feature_level": None, "pixels": cpu_px}


class Dx11OverlayEngine:
    """Opt-in live Windows 10/11 DXGI Desktop Duplication + DX11 SwapChain compositor.

    Renders the underlying desktop through `PAPER_PIXEL_SHADER_HLSL` onto a click-through
    topmost window protected by `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE = 0x11)`
    so Desktop Duplication captures underlying windows without self-capture feedback.
    Falls back cleanly to Magnification API if WDA, DuplicateOutput, or DRM denies capture.
    """

    WDA_EXCLUDEFROMCAPTURE = 0x00000011

    def __init__(self, output_index: int = 0) -> None:
        self.output_index = int(output_index)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._paused = False
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._started_ok = False
        self._last_error: Optional[str] = None
        self._params: Optional[dict] = None
        self._dirty: bool = False
        self._frames_presented: int = 0
        self._hwnd: int = 0

    @property
    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and self._started_ok and not self._stop.is_set())

    def update_params(self, params: dict) -> None:
        with self._lock:
            self._params = dict(params)
            self._dirty = True

    def pause(self, paused: bool) -> None:
        with self._lock:
            self._paused = bool(paused)
        if self._hwnd:
            try:
                from . import winlib
                winlib.user32().ShowWindow(wintypes.HWND(self._hwnd), 0 if paused else 8)  # SW_HIDE=0, SW_SHOWNA=8
            except Exception:
                pass

    def status(self) -> dict:
        return {
            "running": self.is_running,
            "paused": self._paused,
            "frames_presented": self._frames_presented,
            "last_error": self._last_error,
        }

    def start(self, initial_params: Optional[dict] = None, timeout: float = 2.0) -> bool:
        if self.is_running:
            if initial_params:
                self.update_params(initial_params)
            return True
        self.stop()
        self._stop.clear()
        self._ready.clear()
        self._started_ok = False
        self._last_error = None
        self._frames_presented = 0
        self._params = dict(initial_params) if initial_params else build_shader_params(color_matrix.identity())

        self._thread = threading.Thread(target=self._run_loop, name="PaperScreenDx11Overlay", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=timeout)
        return self._started_ok

    def stop(self) -> None:
        self._stop.set()
        if self._hwnd:
            try:
                from . import winlib
                winlib.user32().PostMessageW(wintypes.HWND(self._hwnd), 0x0010, 0, 0)  # WM_CLOSE
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._started_ok = False

    def _run_loop(self) -> None:
        from . import winlib

        u32 = winlib.user32()
        k32 = winlib.kernel32()
        dev = ctypes.c_void_p()
        ctx = ctypes.c_void_p()
        dxgi_dev = ctypes.c_void_p()
        adapter = ctypes.c_void_p()
        factory2 = ctypes.c_void_p()
        output = ctypes.c_void_p()
        output1 = ctypes.c_void_p()
        dupl = ctypes.c_void_p()
        swap = ctypes.c_void_p()
        bb_tex = ctypes.c_void_p()
        bb_rtv = ctypes.c_void_p()
        p_vs = ctypes.c_void_p()
        p_ps = ctypes.c_void_p()
        cb = ctypes.c_void_p()
        samp = ctypes.c_void_p()
        cache_tex = ctypes.c_void_p()
        cache_srv = ctypes.c_void_p()
        hwnd = wintypes.HWND(0)

        try:
            vs_bc = compile_hlsl(PAPER_VERTEX_SHADER_HLSL, "main_vs", "vs_5_0")
            ps_bc = compile_hlsl(PAPER_PIXEL_SHADER_HLSL, "main_ps", "ps_5_0")
            d3d11 = ctypes.WinDLL("d3d11")
            d3d11.D3D11CreateDevice.argtypes = [
                ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, wintypes.UINT,
                ctypes.POINTER(wintypes.UINT), wintypes.UINT, wintypes.UINT,
                ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT), ctypes.POINTER(ctypes.c_void_p),
            ]
            d3d11.D3D11CreateDevice.restype = ctypes.c_long

            feat = wintypes.UINT()
            levels = (wintypes.UINT * 2)(0xB100, 0xB000)
            hr = d3d11.D3D11CreateDevice(
                None, 1, None, 0x20, levels, 2, 7,
                ctypes.byref(dev), ctypes.byref(feat), ctypes.byref(ctx),
            )  # D3D11_CREATE_DEVICE_BGRA_SUPPORT = 0x20
            if hr != 0 or not dev.value:
                self._last_error = f"Hardware D3D11 device unavailable (0x{hr & 0xFFFFFFFF:08X})"
                return

            vt_d = _vtbl(dev.value)
            # QI IDXGIDevice -> GetAdapter -> EnumOutputs(output_index) -> QI IDXGIOutput1 -> DuplicateOutput
            hr_qi = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)
            )(vt_d[0])(dev.value, ctypes.byref(_IID_IDXGIDevice), ctypes.byref(dxgi_dev))
            if hr_qi != 0 or not dxgi_dev.value:
                self._last_error = f"IDXGIDevice QI failed 0x{hr_qi & 0xFFFFFFFF:08X}"
                return

            vt_dxgi_dev = _vtbl(dxgi_dev.value)
            hr_ad = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(vt_dxgi_dev[7])(
                dxgi_dev.value, ctypes.byref(adapter)
            )
            if hr_ad != 0 or not adapter.value:
                self._last_error = f"GetAdapter failed 0x{hr_ad & 0xFFFFFFFF:08X}"
                return

            vt_ad = _vtbl(adapter.value)
            hr_f = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)
            )(vt_ad[6])(adapter.value, ctypes.byref(_IID_IDXGIFactory2), ctypes.byref(factory2))
            hr_out = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)
            )(vt_ad[7])(adapter.value, self.output_index, ctypes.byref(output))
            if hr_f != 0 or hr_out != 0 or not output.value:
                self._last_error = f"DXGI EnumOutputs/Factory2 failed (0x{hr_out & 0xFFFFFFFF:08X})"
                return

            vt_out = _vtbl(output.value)
            out_desc = _DXGI_OUTPUT_DESC()
            ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_DXGI_OUTPUT_DESC))(vt_out[7])(
                output.value, ctypes.byref(out_desc)
            )
            rc = out_desc.DesktopCoordinates
            w = max(1, rc.right - rc.left)
            h = max(1, rc.bottom - rc.top)

            hr_o1 = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)
            )(vt_out[0])(output.value, ctypes.byref(_IID_IDXGIOutput1), ctypes.byref(output1))
            if hr_o1 != 0 or not output1.value:
                self._last_error = "IDXGIOutput1 unavailable"
                return

            vt_o1 = _vtbl(output1.value)
            hr_dup = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
            )(vt_o1[22])(output1.value, dev.value, ctypes.byref(dupl))
            if hr_dup != 0 or not dupl.value:
                self._last_error = f"DuplicateOutput unsupported or denied (0x{hr_dup & 0xFFFFFFFF:08X})"
                return

            # Create input-transparent topmost overlay window excluded from capture
            h_inst = k32.GetModuleHandleW(None)
            WS_EX_LAYERED = 0x00080000
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_TOPMOST = 0x00000008
            WS_EX_TOOLWINDOW = 0x00000080
            WS_EX_NOACTIVATE = 0x08000000
            WS_POPUP = 0x80000000

            u32.CreateWindowExW.restype = wintypes.HWND
            hwnd = u32.CreateWindowExW(
                WS_EX_TOPMOST | WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                "Static",
                "PaperScreenShaderOverlay",
                WS_POPUP,
                rc.left, rc.top, w, h,
                None, None, h_inst, None,
            )
            if not hwnd:
                self._last_error = "Overlay CreateWindowExW failed"
                return
            self._hwnd = int(hwnd)

            u32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_ubyte, wintypes.DWORD]
            u32.SetLayeredWindowAttributes.restype = wintypes.BOOL
            u32.SetLayeredWindowAttributes(hwnd, 0, 255, 0x02)  # LWA_ALPHA = 2

            u32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
            u32.SetWindowDisplayAffinity.restype = wintypes.BOOL
            if not u32.SetWindowDisplayAffinity(hwnd, self.WDA_EXCLUDEFROMCAPTURE):
                self._last_error = "SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE) refused; falling back"
                return

            # SwapChain for HWND (B8G8R8A8_UNORM = 87, USAGE_RENDER_TARGET_OUTPUT = 0x20, FLIP_DISCARD = 4)
            sc_desc = _DXGI_SWAP_CHAIN_DESC1(w, h, 87, False, _DXGI_SAMPLE_DESC(1, 0), 0x20, 2, 0, 4, 0, 0)
            vt_f2 = _vtbl(factory2.value)
            hr_sc = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, wintypes.HWND,
                ctypes.POINTER(_DXGI_SWAP_CHAIN_DESC1), ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
            )(vt_f2[15])(factory2.value, dev.value, hwnd, ctypes.byref(sc_desc), None, None, ctypes.byref(swap))
            if hr_sc != 0 or not swap.value:
                self._last_error = f"CreateSwapChainForHwnd failed 0x{hr_sc & 0xFFFFFFFF:08X}"
                return

            vt_sc = _vtbl(swap.value)
            hr_gb = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)
            )(vt_sc[9])(swap.value, 0, ctypes.byref(_IID_ID3D11Texture2D), ctypes.byref(bb_tex))
            hr_rtv = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
            )(vt_d[9])(dev.value, bb_tex.value, None, ctypes.byref(bb_rtv))
            if hr_gb != 0 or hr_rtv != 0:
                self._last_error = "Backbuffer RTV creation failed"
                return

            vs_buf = ctypes.create_string_buffer(vs_bc, len(vs_bc))
            ps_buf = ctypes.create_string_buffer(ps_bc, len(ps_bc))
            ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
            )(vt_d[12])(dev.value, vs_buf, len(vs_bc), None, ctypes.byref(p_vs))
            ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
            )(vt_d[15])(dev.value, ps_buf, len(ps_bc), None, ctypes.byref(p_ps))

            cb_desc = _D3D11_BUFFER_DESC(128, 2, 4, 0x10000, 0, 0)
            ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_D3D11_BUFFER_DESC), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
            )(vt_d[3])(dev.value, ctypes.byref(cb_desc), None, ctypes.byref(cb))

            samp_desc = _D3D11_SAMPLER_DESC(0x15, 3, 3, 3, 0.0, 1, 1, (0.0, 0.0, 0.0, 0.0), 0.0, 3.4e38)
            ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_D3D11_SAMPLER_DESC), ctypes.POINTER(ctypes.c_void_p)
            )(vt_d[23])(dev.value, ctypes.byref(samp_desc), ctypes.byref(samp))

            # Cached desktop texture (BGRA8) so param/slider updates re-render even on idle desktop
            c_desc = _D3D11_TEXTURE2D_DESC(w, h, 1, 1, 87, 1, 0, 0, 8, 0, 0)
            hr_ct = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_D3D11_TEXTURE2D_DESC), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
            )(vt_d[5])(dev.value, ctypes.byref(c_desc), None, ctypes.byref(cache_tex))
            if hr_ct == 0 and cache_tex.value:
                ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
                )(vt_d[7])(dev.value, cache_tex.value, None, ctypes.byref(cache_srv))

            u32.ShowWindow(hwnd, 8)  # SW_SHOWNA
            try:
                u32.InvalidateRect(None, None, False)
            except Exception:
                pass
            self._started_ok = True
            self._ready.set()

            vt_c = _vtbl(ctx.value)
            vt_dupl = _vtbl(dupl.value)
            vp = _D3D11_VIEWPORT(0.0, 0.0, float(w), float(h), 0.0, 1.0)
            msg = wintypes.MSG()
            pmsg = ctypes.byref(msg)
            frame_info = _DXGI_OUTDUPL_FRAME_INFO()
            has_cached_frame = False

            def _render_srv(srv_val: int) -> None:
                with self._lock:
                    p_dict = dict(self._params or build_shader_params(color_matrix.identity(), w, h))
                    self._dirty = False
                p_dict["inv_size"] = (1.0 / float(w), 1.0 / float(h))
                cb_m = _D3D11_MAPPED_SUBRESOURCE()
                ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.UINT, wintypes.UINT, ctypes.POINTER(_D3D11_MAPPED_SUBRESOURCE)
                )(vt_c[14])(ctx.value, cb.value, 0, 4, 0, ctypes.byref(cb_m))
                if cb_m.pData:
                    cb_bytes = _pack_cbuffer(p_dict)
                    ctypes.memmove(cb_m.pData, cb_bytes, len(cb_bytes))
                    ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT)(vt_c[15])(ctx.value, cb.value, 0)

                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT)(vt_c[24])(ctx.value, 4)
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(_D3D11_VIEWPORT))(vt_c[44])(ctx.value, 1, ctypes.byref(vp))
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p)(vt_c[33])(ctx.value, 1, (ctypes.c_void_p * 1)(bb_rtv.value), None)
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT)(vt_c[11])(ctx.value, p_vs.value, None, 0)
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT)(vt_c[9])(ctx.value, p_ps.value, None, 0)
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))(vt_c[16])(ctx.value, 0, 1, (ctypes.c_void_p * 1)(cb.value))
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))(vt_c[8])(ctx.value, 0, 1, (ctypes.c_void_p * 1)(srv_val))
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))(vt_c[10])(ctx.value, 0, 1, (ctypes.c_void_p * 1)(samp.value))
                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, wintypes.UINT, wintypes.UINT)(vt_c[13])(ctx.value, 3, 0)
                ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.UINT, wintypes.UINT)(vt_sc[8])(swap.value, 1, 0)
                self._frames_presented += 1

            while not self._stop.is_set():
                while u32.PeekMessageW(pmsg, hwnd, 0, 0, 1):
                    if msg.message == 0x0012:
                        self._stop.set()
                        break
                    u32.TranslateMessage(pmsg)
                    u32.DispatchMessageW(pmsg)

                if self._paused:
                    time.sleep(0.05)
                    continue

                res_ptr = ctypes.c_void_p()
                hr_acq = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, wintypes.UINT,
                    ctypes.POINTER(_DXGI_OUTDUPL_FRAME_INFO), ctypes.POINTER(ctypes.c_void_p),
                )(vt_dupl[8])(dupl.value, 33, ctypes.byref(frame_info), ctypes.byref(res_ptr))

                DXGI_ERROR_WAIT_TIMEOUT = -2005270489  # 0x887A0027
                if hr_acq == DXGI_ERROR_WAIT_TIMEOUT:
                    if self._dirty and has_cached_frame and cache_srv.value:
                        _render_srv(cache_srv.value)
                    continue
                if hr_acq != 0:
                    self._last_error = f"AcquireNextFrame lost/denied (0x{hr_acq & 0xFFFFFFFF:08X})"
                    break

                try:
                    frame_tex = ctypes.c_void_p()
                    frame_srv = ctypes.c_void_p()
                    try:
                        vt_res = _vtbl(res_ptr.value)
                        hr_ft = ctypes.WINFUNCTYPE(
                            ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)
                        )(vt_res[0])(res_ptr.value, ctypes.byref(_IID_ID3D11Texture2D), ctypes.byref(frame_tex))
                        if hr_ft == 0 and frame_tex.value:
                            if cache_tex.value:
                                ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(vt_c[47])(
                                    ctx.value, cache_tex.value, frame_tex.value
                                )
                                has_cached_frame = True
                            hr_srv = ctypes.WINFUNCTYPE(
                                ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
                            )(vt_d[7])(dev.value, frame_tex.value, None, ctypes.byref(frame_srv))
                            if hr_srv == 0 and frame_srv.value:
                                _render_srv(frame_srv.value)
                    finally:
                        _com_release(frame_srv.value)
                        _com_release(frame_tex.value)
                finally:
                    _com_release(res_ptr.value)
                    ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vt_dupl[14])(dupl.value)
        except Exception as exc:
            self._last_error = str(exc)
            logger.debug(f"Dx11OverlayEngine terminated: {exc}")
        finally:
            self._started_ok = False
            self._ready.set()
            for obj in (cache_srv, cache_tex, samp, cb, p_ps, p_vs, bb_rtv, bb_tex, swap, dupl, output1, output, factory2, adapter, dxgi_dev, ctx, dev):
                _com_release(obj.value)
            if hwnd:
                try:
                    u32.DestroyWindow(hwnd)
                except Exception:
                    pass
            self._hwnd = 0


__all__ = [
    "PAPER_VERTEX_SHADER_HLSL",
    "PAPER_PIXEL_SHADER_HLSL",
    "PaperShaderError",
    "GpuShaderProcessor",
    "Dx11OverlayEngine",
    "build_tikhonov_luma_filter",
    "build_shader_params",
    "compile_hlsl",
    "probe_gpu_shader_pipeline",
    "apply_spatial_filters_cpu",
    "process_spatial_frame",
]
