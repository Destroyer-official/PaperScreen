"""Pure-Python color matrix builder and colorimetry engine for PaperScreen.

MAGCOLOREFFECT convention (verified against Microsoft's canonical invert
sample, which places translation 1s in the LAST ROW):

    out(R,G,B,A) = (r, g, b, a, 1) * M      (row vector times matrix)

i.e. input channels index ROWS, output channels index COLUMNS, and
M[4][0..2] are per-channel constant offsets (translation). The identity
matrix (and thus MS's grayscale example) is symmetric, which is why this
is easy to get wrong; the invert sample (1 - x) disambiguates it.

Colorimetry & Visual Ergonomics capabilities:
- Classic Tanner Helland channel gains (default for golden preset calibration).
- CIE 1931 Planckian & D-series Daylight locus + 3x3 Bradford Chromatic Adaptation.
- APCA (W3C WCAG 3.0 0.0.98G-4g) perceptual lightness contrast (Lc) & halation audit.
- CIE S 026:2018 sRGB Melanopic Daylight Efficacy Ratio (mDER) & stimulus reduction.
"""

from __future__ import annotations

import math
from typing import Dict, Sequence, Tuple

Matrix = Tuple[Tuple[float, float, float, float, float], ...]
Mat3 = Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]

LUMA_WEIGHTS: Dict[str, Sequence[float]] = {
    # Paper-balanced luma weights (0.34 R, 0.36 G, 0.30 B)
    # Calibrated for reading comfort on emissive displays, avoiding the 71.5% green skew of standard Rec. 709.
    "paper": (0.34, 0.36, 0.30),
}

# Standard IEC 61966-2-1 sRGB <-> CIE XYZ (D65 2-deg) matrices
_M_SRGB_TO_XYZ: Mat3 = (
    (0.4124564, 0.3575761, 0.1804375),
    (0.2126729, 0.7151522, 0.0721750),
    (0.0193339, 0.1191920, 0.9503041),
)
_M_XYZ_TO_SRGB: Mat3 = (
    (3.2404542, -1.5371385, -0.4985314),
    (-0.9692660, 1.8760108, 0.0415560),
    (0.0556434, -0.2040259, 1.0572252),
)

# Bradford cone response matrix and its inverse (Lam 1985 / ICC standard)
_M_BRADFORD: Mat3 = (
    (0.8951000, 0.2664000, -0.1614000),
    (-0.7502000, 1.7135000, 0.0367000),
    (0.0389000, -0.0685000, 1.0296000),
)
_M_BRADFORD_INV: Mat3 = (
    (0.9869929, -0.1470543, 0.1599627),
    (0.4323053, 0.5183603, 0.0492912),
    (-0.0085287, 0.0400428, 0.9684867),
)

# D65 standard illuminant XYZ (Y = 1.0)
_XYZ_D65: Tuple[float, float, float] = (0.95047, 1.00000, 1.08883)

# CIE S 026 sRGB primary melanopic weights (normalized so white (1,1,1) at D65 has mDER = 1.0)
# Based on melanopsin peak sensitivity (~480 nm) relative to BT.709/sRGB primaries.
_MELANOPIC_SRGB_WEIGHTS: Tuple[float, float, float] = (0.0013, 0.3812, 0.6175)
_PHOTOPIC_SRGB_WEIGHTS: Tuple[float, float, float] = (0.2126729, 0.7151522, 0.0721750)


def identity() -> Matrix:
    return (
        (1.0, 0.0, 0.0, 0.0, 0.0),
        (0.0, 1.0, 0.0, 0.0, 0.0),
        (0.0, 0.0, 1.0, 0.0, 0.0),
        (0.0, 0.0, 0.0, 1.0, 0.0),
        (0.0, 0.0, 0.0, 0.0, 1.0),
    )


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


# CIECAM16 CAT16 cone transform matrix
_M_CAM16: Mat3 = (
    (0.401288, 0.650173, -0.051461),
    (-0.250268, 1.204414, 0.045854),
    (-0.002079, 0.048952, 0.953127),
)


def srgb_to_cam16_hk(rgb: Tuple[float, float, float], adapting_nits: float = 40.0) -> dict:
    """Compute CIECAM16 correlates + Hellwig & Fairchild (2022-2024) Helmholtz-Kohlrausch lightness J_hk.

    Accounts for the Helmholtz-Kohlrausch effect where higher chromatic purity increases
    perceived lightness relative to an achromatic gray of equal luminance Y.
    """
    rl, gl, bl = (srgb_to_linear(c) * 100.0 for c in rgb)
    x, y, z = _mat3_vec(_M_SRGB_TO_XYZ, (rl, gl, bl))
    xw, yw, zw = (_XYZ_D65[0] * 100.0, _XYZ_D65[1] * 100.0, _XYZ_D65[2] * 100.0)

    la = max(1.0, float(adapting_nits))
    yb = 20.0
    c_sur, nc, f_sur = 0.69, 1.0, 1.0
    k = 1.0 / (5.0 * la + 1.0)
    k4 = k ** 4
    fl = 0.2 * k4 * (5.0 * la) + 0.1 * ((1.0 - k4) ** 2) * ((5.0 * la) ** (1.0 / 3.0))
    n = yb / yw
    z_exp = 1.48 + math.sqrt(n)
    nbb = 0.725 * (n ** -0.2)
    ncb = nbb

    d_adapt = _clamp(f_sur * (1.0 - (1.0 / 3.6) * math.exp((-la - 42.0) / 92.0)), 0.0, 1.0)
    rw, gw, bw = _mat3_vec(_M_CAM16, (xw, yw, zw))
    r_c, g_c, b_c = _mat3_vec(_M_CAM16, (x, y, z))

    dr = d_adapt * (yw / rw) + 1.0 - d_adapt
    dg = d_adapt * (yw / gw) + 1.0 - d_adapt
    db = d_adapt * (yw / bw) + 1.0 - d_adapt

    def _comp(v: float) -> float:
        av = abs(fl * v / 100.0) ** 0.42
        res = (400.0 * av) / (av + 27.13)
        return (-res if v < 0.0 else res) + 0.1

    ra, ga, ba = _comp(dr * r_c), _comp(dg * g_c), _comp(db * b_c)
    rw_a, gw_a, bw_a = _comp(dr * rw), _comp(dg * gw), _comp(db * bw)

    a = ra - (12.0 * ga / 11.0) + (ba / 11.0)
    b_opp = (ra + ga - 2.0 * ba) / 9.0
    u_ach = (20.0 * ra + 20.0 * ga + 21.0 * ba) / 20.0
    p2 = (40.0 * ra + 20.0 * ga + ba) / 20.0
    p2_w = (40.0 * rw_a + 20.0 * gw_a + bw_a) / 20.0

    ach = p2 * nbb
    aw = max(1e-6, p2_w * nbb)
    j = 100.0 * ((max(0.0, ach) / aw) ** (c_sur * z_exp)) if ach > 0.0 else 0.0

    h_rad = math.atan2(b_opp, a) % (2.0 * math.pi)
    h_deg = math.degrees(h_rad)
    et = 0.25 * (math.cos(h_rad + 2.0) + 3.8)
    p1 = (50000.0 / 13.0) * nc * ncb * et
    denom = u_ach + 0.305
    t_val = (p1 * math.hypot(a, b_opp)) / max(1e-6, denom)
    alpha = (t_val ** 0.9) * ((1.64 - (0.29 ** n)) ** 0.73)
    c_val = alpha * math.sqrt(max(0.0, j) / 100.0)
    m_val = c_val * (fl ** 0.25)

    # Hellwig, Stolitzka & Fairchild (2022-2024) H-K hue factor and additive lightness term
    f_hk = (
        -0.160 * math.cos(h_rad)
        + 0.132 * math.cos(2.0 * h_rad)
        - 0.405 * math.sin(h_rad)
        + 0.080 * math.sin(2.0 * h_rad)
        + 0.792
    )
    j_hk = j + max(0.0, f_hk) * (max(0.0, c_val) ** 0.587)

    return {
        "J": round(j, 2),
        "C": round(c_val, 2),
        "M": round(m_val, 2),
        "h": round(h_deg, 1),
        "J_hk": round(j_hk, 2),
    }


def cam16_hk_paper_matrix(
    kelvin: float = 4400.0,
    desaturation: float = 0.65,
    black_floor: float = 0.10,
    white_ceiling: float = 0.90,
    contrast: float = 1.04,
    luminance: float = 1.0,
) -> Matrix:
    """Build a 5x5 paper matrix with Bradford adaptation + Hellwig-Fairchild H-K lightness invariance.

    Compensates luminance scaling so warm chromatic tints maintain equal perceived
    CIECAM16 Helmholtz-Kohlrausch lightness (J_hk) to achromatic parchment paper.
    """
    m_base = bradford_paper_matrix(
        kelvin=kelvin,
        desaturation=desaturation,
        black_floor=black_floor,
        white_ceiling=white_ceiling,
        contrast=contrast,
        luminance=luminance,
    )
    lm = _clamp(luminance, 0.05, 1.0)
    ref_v = _clamp(lm * _clamp(white_ceiling, 0.2, 1.0), 0.05, 1.0)
    target_j_hk = srgb_to_cam16_hk((ref_v, ref_v, ref_v))["J_hk"]
    out_w = apply_matrix(m_base, (1.0, 1.0, 1.0))
    cur_j_hk = srgb_to_cam16_hk(out_w)["J_hk"]

    if cur_j_hk > 1e-3 and target_j_hk > 1e-3:
        # Iterative bisection on luminance multiplier to equalize H-K perceived lightness J_hk
        lo, hi = 0.75, 1.25
        best_m = m_base
        for _ in range(10):
            mid = 0.5 * (lo + hi)
            cand = bradford_paper_matrix(
                kelvin=kelvin,
                desaturation=desaturation,
                black_floor=black_floor,
                white_ceiling=min(1.0, white_ceiling * mid),
                contrast=contrast,
                luminance=lm,
            )
            cw = apply_matrix(cand, (1.0, 1.0, 1.0))
            cj = srgb_to_cam16_hk(cw)["J_hk"]
            best_m = cand
            if cj < target_j_hk:
                lo = mid
            else:
                hi = mid
        return best_m
    return m_base


def lens_optical_density(wavelength_nm: float, age: int = 32) -> float:
    """Crystalline lens spectral optical density D(lambda, age) per Pokorny-Smith-Lutze (1987) / CIE 203.

    Captures linear lens yellowing of +0.12 OD/decade (ages 20..60) and accelerated
    +0.40 OD/decade above age 60 at 400 nm reference, attenuated across visible blue/cyan.
    """
    a = _clamp(float(age), 5.0, 100.0)
    wl = _clamp(float(wavelength_nm), 380.0, 700.0)

    # Pokorny et al. two-component aging shift relative to age 32 at 400 nm
    def _od400(yr: float) -> float:
        base = 0.30
        if yr <= 20.0:
            return base - 0.06 * ((20.0 - yr) / 15.0)
        if yr <= 60.0:
            return base + 0.12 * ((yr - 20.0) / 10.0)
        return base + 0.12 * 4.0 + 0.40 * ((yr - 60.0) / 10.0)

    # Short-wavelength exponential lens absorption profile (van Norren / CIE 203 envelope)
    spectral_w = math.exp(-max(0.0, wl - 380.0) / 48.0)
    if wl >= 580.0:
        spectral_w *= max(0.0, (700.0 - wl) / 120.0)
    return max(0.01, _od400(a) * spectral_w)


def age_melanopic_correction(age: int = 32) -> float:
    """Compute age-dependent retinal melanopic correction k_mel(age) per CIE 203 / Sanchez-Cano et al.

    Returns tau_mel(age) / tau_mel(32) where reference observer age=32 yields exact 1.000.
    """
    a = _clamp(float(age), 5.0, 100.0)
    if abs(a - 32.0) < 0.5:
        return 1.0

    num = 0.0
    den = 0.0
    for wl in range(400, 625, 5):
        # Analytic Dartnall/CIE S 026 melanopsin action spectrum centered at 480 nm
        x = (wl - 480.0) / 36.0
        s_mel = math.exp(-0.5 * (x * x)) * (1.0 - 0.12 * max(0.0, (wl - 480.0) / 60.0))
        s_mel = max(0.0, s_mel)
        t_age = 10.0 ** (-lens_optical_density(float(wl), int(round(a))))
        t_ref = 10.0 ** (-lens_optical_density(float(wl), 32))
        num += s_mel * t_age
        den += s_mel * t_ref

    return round(num / max(1e-9, den), 4)


def srgb_to_linear(c: float) -> float:
    """Convert gamma-encoded sRGB channel (0..1) to linear light (IEC 61966-2-1)."""
    c = _clamp(c, 0.0, 1.0)
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(c: float) -> float:
    """Convert linear light channel (0..1) to gamma-encoded sRGB (IEC 61966-2-1)."""
    c = _clamp(c, 0.0, 1.0)
    if c <= 0.0031308:
        return c * 12.92
    return 1.055 * (c ** (1.0 / 2.4)) - 0.055


def _mat3_mul(a: Mat3, b: Mat3) -> Mat3:
    return tuple(
        tuple(sum(a[r][k] * b[k][c] for k in range(3)) for c in range(3))
        for r in range(3)
    )  # type: ignore[return-value]


def _mat3_vec(m: Mat3, v: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (
        m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
        m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
        m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
    )


def cct_to_xy(kelvin: float, use_daylight_locus: bool = True) -> Tuple[float, float]:
    """Compute CIE 1931 (x, y) chromaticity coordinates for a CCT (1667 K..25000 K).

    Uses the CIE D-series daylight locus for 4000 K..25000 K when `use_daylight_locus`
    is True, and Kang et al. (2002) Planckian locus approximation for 1667 K..4000 K
    (or all temperatures when `use_daylight_locus=False`).
    """
    t = _clamp(float(kelvin), 1667.0, 25000.0)
    if use_daylight_locus and t >= 4000.0:
        if t <= 7000.0:
            xd = (
                -4.6070e9 / (t ** 3)
                + 2.9678e6 / (t ** 2)
                + 0.09911e3 / t
                + 0.244063
            )
        else:
            xd = (
                -2.0064e9 / (t ** 3)
                + 1.9018e6 / (t ** 2)
                + 0.24748e3 / t
                + 0.237040
            )
        yd = -3.000 * (xd ** 2) + 2.870 * xd - 0.275
        return (xd, yd)

    # Kang et al. (2002) Planckian locus
    if t <= 4000.0:
        xc = (
            -0.2661239e9 / (t ** 3)
            - 0.2343589e6 / (t ** 2)
            + 0.8776956e3 / t
            + 0.179910
        )
    else:
        xc = (
            -3.0258469e9 / (t ** 3)
            + 2.1070379e6 / (t ** 2)
            + 0.2226347e3 / t
            + 0.240390
        )

    if t <= 2222.0:
        yc = -1.1063814 * (xc ** 3) - 1.34811020 * (xc ** 2) + 2.18555832 * xc - 0.20219683
    elif t <= 4000.0:
        yc = -0.9549476 * (xc ** 3) - 1.37418593 * (xc ** 2) + 2.09137015 * xc - 0.16748867
    else:
        yc = 3.0817580 * (xc ** 3) - 5.87338670 * (xc ** 2) + 3.75112997 * xc - 0.37001483
    return (xc, yc)


def xy_to_xyz(x: float, y: float, Y: float = 1.0) -> Tuple[float, float, float]:
    """Convert CIE 1931 (x, y) chromaticity to XYZ tristimulus values."""
    if y <= 1e-9:
        return (0.0, 0.0, 0.0)
    return ((x * Y) / y, Y, ((1.0 - x - y) * Y) / y)


def bradford_cat_matrix(
    src_xyz: Tuple[float, float, float],
    dst_xyz: Tuple[float, float, float],
) -> Mat3:
    """Compute 3x3 Bradford Chromatic Adaptation Matrix in XYZ space."""
    lms_src = _mat3_vec(_M_BRADFORD, src_xyz)
    lms_dst = _mat3_vec(_M_BRADFORD, dst_xyz)
    gains = (
        lms_dst[0] / lms_src[0] if abs(lms_src[0]) > 1e-9 else 1.0,
        lms_dst[1] / lms_src[1] if abs(lms_src[1]) > 1e-9 else 1.0,
        lms_dst[2] / lms_src[2] if abs(lms_src[2]) > 1e-9 else 1.0,
    )
    diag: Mat3 = (
        (gains[0], 0.0, 0.0),
        (0.0, gains[1], 0.0),
        (0.0, 0.0, gains[2]),
    )
    return _mat3_mul(_M_BRADFORD_INV, _mat3_mul(diag, _M_BRADFORD))


def bradford_srgb_matrix(kelvin: float, gamma_encoded: bool = True) -> Mat3:
    """Compute normalized 3x3 sRGB white-point adaptation matrix using Bradford CAT.

    Adapts D65 sRGB colors toward the target CCT white point while preserving
    perceptual hue relationships in cone response space. When `gamma_encoded` is True
    (for MAGCOLOREFFECT operating directly on gamma-2.2 desktop pixels), rows are
    calibrated via the IEC 61966-2-1 OETF so white (1,1,1) maps to the true
    gamma-encoded target CCT rather than double-attenuating blue by ^2.2.
    At 6500 K, returns exact identity.
    """
    if abs(kelvin - 6500.0) < 1.0:
        return ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    x, y = cct_to_xy(kelvin, use_daylight_locus=(kelvin >= 4000.0))
    dst_xyz = xy_to_xyz(x, y, Y=1.0)
    cat_xyz = bradford_cat_matrix(_XYZ_D65, dst_xyz)
    m_srgb = _mat3_mul(_M_XYZ_TO_SRGB, _mat3_mul(cat_xyz, _M_SRGB_TO_XYZ))

    white_out = _mat3_vec(m_srgb, (1.0, 1.0, 1.0))
    top = max(white_out[0], white_out[1], white_out[2], 1e-6)
    white_norm = tuple(_clamp(w / top, 0.0, 1.0) for w in white_out)

    if gamma_encoded:
        target_white = tuple(linear_to_srgb(w) for w in white_norm)
        t_top = max(target_white[0], target_white[1], target_white[2], 1e-6)
        target_white = tuple(w / t_top for w in target_white)
        scales = tuple(
            (target_white[r] / white_out[r]) if abs(white_out[r]) > 1e-6 else 1.0
            for r in range(3)
        )
    else:
        scales = (1.0 / top, 1.0 / top, 1.0 / top)

    return tuple(
        tuple(m_srgb[r][c] * scales[r] for c in range(3))
        for r in range(3)
    )  # type: ignore[return-value]


def kelvin_to_rgb(kelvin: float) -> Tuple[float, float, float]:
    """Approximate blackbody RGB (0..1). Tanner Helland's approximation."""
    k = _clamp(kelvin, 1000.0, 15000.0) / 100.0
    if k <= 66.0:
        r = 255.0
        g = 99.4708025861 * math.log(k) - 161.1195681661
    else:
        r = 329.698727446 * ((k - 60.0) ** -0.1332047592)
        g = 288.1221695283 * ((k - 60.0) ** -0.0755148492)
    if k >= 66.0:
        b = 255.0
    elif k <= 19.0:
        b = 0.0
    else:
        b = 138.5177312231 * math.log(k - 10.0) - 305.0447927307
    return (
        _clamp(r, 0.0, 255.0) / 255.0,
        _clamp(g, 0.0, 255.0) / 255.0,
        _clamp(b, 0.0, 255.0) / 255.0,
    )


def tint_gains(kelvin: float) -> Tuple[float, float, float]:
    """Per-output-channel gains for a white-point shift toward `kelvin`.

    Normalized so the strongest channel is 1.0 (like f.lux): warm points
    keep red full and attenuate blue. Never exceeds 1 => no channel clips.
    Standard sRGB D65 (6500 K) is strictly neutral (1.0, 1.0, 1.0).
    """
    if abs(kelvin - 6500.0) < 1.0:
        return (1.0, 1.0, 1.0)
    r, g, b = kelvin_to_rgb(kelvin)
    top = max(r, g, b)
    if top <= 0.0:
        return (1.0, 1.0, 1.0)
    return (r / top, g / top, b / top)


def paper_matrix(
    kelvin: float = 4600.0,
    desaturation: float = 0.35,
    black_floor: float = 0.10,
    white_ceiling: float = 0.92,
    contrast: float = 1.0,
    luminance: float = 1.0,
    color_science: str = "classic",
) -> Matrix:
    """Build the 5x5 paper-effect matrix in MAGCOLOREFFECT orientation.

    Pixel pipeline (per output channel c, gains g_c from `kelvin`):
      L   = luma(r,g,b)                        # wr·r + wg·g + wb·b
      x   = (1-d)·in_c + d·L                   # desaturate toward luma
      y   = k·x + (1-k)·0.5                    # contrast pivot at mid-gray
      out = g_c·Lm·(floor + (ceiling-floor)·y) # tone map to paper range

    When `color_science="bradford"`, replaces simple diagonal RGB scaling with
    a full 3x3 CIE 1931 Bradford Chromatic Adaptation Transform from D65 to
    the target CCT along the CIE Daylight / Kang Planckian locus.

    `luminance` (0.05..1.0) scales the whole output range. This is the
    PWM-aware dimming path: reducing pixel luminance via the matrix keeps
    the panel's backlight duty cycle unchanged on monitors that dim by PWM.
    """
    if color_science == "bradford":
        return bradford_paper_matrix(
            kelvin=kelvin,
            desaturation=desaturation,
            black_floor=black_floor,
            white_ceiling=white_ceiling,
            contrast=contrast,
            luminance=luminance,
        )
    if color_science == "cam16_hk":
        return cam16_hk_paper_matrix(
            kelvin=kelvin,
            desaturation=desaturation,
            black_floor=black_floor,
            white_ceiling=white_ceiling,
            contrast=contrast,
            luminance=luminance,
        )

    d = _clamp(desaturation, 0.0, 1.0)
    s = 1.0 - d
    k = _clamp(contrast, 0.2, 2.0)
    wr, wg, wb = LUMA_WEIGHTS["paper"]
    floor = _clamp(black_floor, 0.0, 0.5)
    ceiling = _clamp(white_ceiling, floor + 0.01, 1.0)
    gains = tint_gains(kelvin)
    lm = _clamp(luminance, 0.05, 1.0)

    span = ceiling - floor

    # M[in][out]; rows 0..2 are r,g,b inputs; cols 0..2 are r,g,b outputs.
    m = [[0.0] * 5 for _ in range(5)]
    for out_c in range(3):
        for in_c in range(3):
            mix = (s if in_c == out_c else 0.0) + d * (wr, wg, wb)[in_c]
            m[in_c][out_c] = gains[out_c] * lm * span * k * mix

    # translation: floor + (ceiling-floor)·(1-k)/2, per channel
    for out_c in range(3):
        m[4][out_c] = gains[out_c] * lm * (floor + span * (1.0 - k) / 2.0)

    # structural rows/columns
    m[3][3] = 1.0
    m[4][4] = 1.0

    return tuple(tuple(row) for row in m)


def bradford_paper_matrix(
    kelvin: float = 4400.0,
    desaturation: float = 0.65,
    black_floor: float = 0.10,
    white_ceiling: float = 0.90,
    contrast: float = 1.04,
    luminance: float = 1.0,
) -> Matrix:
    """Build a 5x5 paper-effect matrix using CIE 1931 Bradford Chromatic Adaptation.

    Composes the paper desaturation + contrast + floor/ceiling tone-mapping
    3x3 linear stage with the 3x3 Bradford sRGB cone-adaptation matrix (D65 -> CCT).
    Unlike naive diagonal channel gains, Bradford adaptation preserves perceptual
    hue relationships across the color wheel.
    """
    d = _clamp(desaturation, 0.0, 1.0)
    s = 1.0 - d
    k = _clamp(contrast, 0.2, 2.0)
    wr, wg, wb = LUMA_WEIGHTS["paper"]
    floor = _clamp(black_floor, 0.0, 0.5)
    ceiling = _clamp(white_ceiling, floor + 0.01, 1.0)
    lm = _clamp(luminance, 0.05, 1.0)
    span = ceiling - floor

    # Column-vector 3x3 stage A and offset b before chromatic adaptation
    luma_w = (wr, wg, wb)
    a_col = [
        [lm * span * k * ((s if r == c else 0.0) + d * luma_w[c]) for c in range(3)]
        for r in range(3)
    ]
    b_val = lm * (floor + span * (1.0 - k) / 2.0)
    b_vec = (b_val, b_val, b_val)

    m_cat = bradford_srgb_matrix(kelvin)

    # Compose: out_col = M_cat @ (A_col @ in_col + b_vec)
    # In MAGCOLOREFFECT row-vector form: M_mag[in_c][out_c] = (M_cat @ A_col)[out_c][in_c]
    m_comb = _mat3_mul(m_cat, tuple(tuple(row) for row in a_col))  # type: ignore[arg-type]
    b_comb = _mat3_vec(m_cat, b_vec)

    m = [[0.0] * 5 for _ in range(5)]
    for in_c in range(3):
        for out_c in range(3):
            m[in_c][out_c] = m_comb[out_c][in_c]
    for out_c in range(3):
        m[4][out_c] = b_comb[out_c]

    m[3][3] = 1.0
    m[4][4] = 1.0
    return tuple(tuple(row) for row in m)


def lerp_matrix(a: Matrix, b: Matrix, t: float) -> Matrix:
    """Linear interpolation between two matrices (for smooth transitions)."""
    if t <= 0.0:
        return a
    if t >= 1.0:
        return b
    return tuple(
        tuple(a[r][c] + (b[r][c] - a[r][c]) * t for c in range(5))
        for r in range(5)
    )


def ease(t: float) -> float:
    """Ease-in-out cubic for flicker-free transitions (30+ fps stepping)."""
    t = _clamp(t, 0.0, 1.0)
    if t < 0.5:
        return 4.0 * t * t * t
    return 1.0 - ((-2.0 * t + 2.0) ** 3) / 2.0


def apply_matrix(m, rgb: Tuple[float, float, float]) -> Tuple[float, float, float]:
    """Apply matrix per the magnifier convention: (r,g,b,a=1,w=1) * M."""
    r, g, b = rgb
    vec = (r, g, b, 1.0, 1.0)
    out = []
    for out_c in range(3):
        v = sum(vec[i] * m[i][out_c] for i in range(5))
        out.append(_clamp(v, 0.0, 1.0))
    return (out[0], out[1], out[2])


def is_achromatic(matrix: Matrix, tolerance: float = 1e-5) -> bool:
    """Return True if matrix maps every input to strictly equal R, G, B channels (neutral grayscale)."""
    # For a matrix to be strictly achromatic, all columns 0, 1, 2 must be identical
    for row in range(5):
        c0, c1, c2 = matrix[row][0], matrix[row][1], matrix[row][2]
        if abs(c0 - c1) > tolerance or abs(c0 - c2) > tolerance:
            return False
    return True


def inverted_paper_matrix(
    kelvin: float = 4600.0,
    desaturation: float = 0.20,
    black_floor: float = 0.10,
    white_ceiling: float = 0.90,
    luminance: float = 1.0,
) -> Matrix:
    """Dark-mode paper matrix with chromatic polarity inversion.

    Rather than naive negative RGB inversion (which turns red to cyan and blue
    to yellow), this transform applies cross-channel coupling designed to invert
    background/foreground luminance while preserving primary chromatic dominance
    (e.g., maintaining red emphasis on diff deletions and blue emphasis on links/syntax).
    Hues are mapped onto warm dark charcoal paper (#1A1816) with parchment text (#EAE2D0).
    Note: Due to channel clipping and cross-weighting, this is an artistic syntax-preserving
    transform rather than a mathematically complete hue-angle invariant color space engine.
    """
    d = _clamp(desaturation, 0.0, 1.0)
    wr, wg, wb = LUMA_WEIGHTS["paper"]
    floor = _clamp(black_floor, 0.0, 0.5)
    ceiling = _clamp(white_ceiling, floor + 0.01, 1.0)
    gains = tint_gains(kelvin)
    lm = _clamp(luminance, 0.05, 1.0)
    span = ceiling - floor

    c_diag = 0.3333333
    c_off = -0.6666667
    luma_w = (wr, wg, wb)

    m = [[0.0] * 5 for _ in range(5)]
    for in_c in range(3):
        for out_c in range(3):
            smart_w = c_diag if in_c == out_c else c_off
            mono_w = -luma_w[in_c]
            w_eff = (1.0 - d) * smart_w + d * mono_w
            m[in_c][out_c] = gains[out_c] * lm * span * w_eff

    for out_c in range(3):
        m[4][out_c] = gains[out_c] * lm * ceiling

    m[3][3] = 1.0
    m[4][4] = 1.0
    return tuple(tuple(row) for row in m)


# ---------------------------------------------------------------------------
# Visual Ergonomics & Circadian Metrics (APCA WCAG 3.0 + CIE S 026 Melanopic)
# ---------------------------------------------------------------------------

def srgb_to_apca_y(rgb: Tuple[float, float, float]) -> float:
    """Convert normalized sRGB (0..1) to APCA 0.0.98G-4g perceived luminance Y."""
    r = _clamp(rgb[0], 0.0, 1.0) ** 2.4
    g = _clamp(rgb[1], 0.0, 1.0) ** 2.4
    b = _clamp(rgb[2], 0.0, 1.0) ** 2.4
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    if y < 0.022:
        y += (0.022 - y) ** 1.414
    return y


def apca_contrast(
    text_rgb: Tuple[float, float, float],
    bg_rgb: Tuple[float, float, float],
) -> float:
    """Calculate APCA 0.0.98G-4g perceptual Lightness Contrast (Lc in -108..+106).

    Inputs are normalized RGB tuples in [0.0, 1.0].
    Positive Lc indicates dark text on a light background; negative Lc indicates
    light text on a dark background. Ergonomic reading comfort for body text
    typically sits in |Lc| 65..95 (avoiding extreme >100 glare/halation).
    """
    y_txt = srgb_to_apca_y(text_rgb)
    y_bg = srgb_to_apca_y(bg_rgb)
    if abs(y_bg - y_txt) < 0.0005:
        return 0.0

    if y_bg > y_txt:
        sapc = (y_bg ** 0.56 - y_txt ** 0.57) * 1.14
        if sapc < 0.1:
            return 0.0
        sapc -= 0.027
    else:
        sapc = (y_bg ** 0.65 - y_txt ** 0.62) * 1.14
        if abs(sapc) < 0.1:
            return 0.0
        sapc += 0.027
    return sapc * 100.0


def wcag2_contrast_ratio(
    rgb_a: Tuple[float, float, float],
    rgb_b: Tuple[float, float, float],
) -> float:
    """Compute standard WCAG 2.x relative luminance contrast ratio (1.0..21.0)."""
    def _rel_y(rgb: Tuple[float, float, float]) -> float:
        rl, gl, bl = (srgb_to_linear(c) for c in rgb)
        return _PHOTOPIC_SRGB_WEIGHTS[0] * rl + _PHOTOPIC_SRGB_WEIGHTS[1] * gl + _PHOTOPIC_SRGB_WEIGHTS[2] * bl

    y1 = _rel_y(rgb_a)
    y2 = _rel_y(rgb_b)
    hi, lo = max(y1, y2), min(y1, y2)
    return (hi + 0.05) / (lo + 0.05)


def melanopic_der(rgb: Tuple[float, float, float]) -> float:
    """Estimate CIE S 026 Melanopic Daylight Efficacy Ratio (mDER) of an sRGB white.

    Uses linearized IEC 61966-2-1 sRGB channels and BT.709-calibrated melanopsin
    spectral weighting (D65 white (1,1,1) => mDER = 1.000).
    """
    rl, gl, bl = (srgb_to_linear(c) for c in rgb)
    photopic = (
        _PHOTOPIC_SRGB_WEIGHTS[0] * rl
        + _PHOTOPIC_SRGB_WEIGHTS[1] * gl
        + _PHOTOPIC_SRGB_WEIGHTS[2] * bl
    )
    if photopic <= 1e-9:
        return 0.0
    mel = (
        _MELANOPIC_SRGB_WEIGHTS[0] * rl
        + _MELANOPIC_SRGB_WEIGHTS[1] * gl
        + _MELANOPIC_SRGB_WEIGHTS[2] * bl
    )
    return mel / photopic


def melanopic_stimulus(rgb: Tuple[float, float, float]) -> float:
    """Absolute normalized melanopic stimulus (D65 full white (1,1,1) = 1.0)."""
    rl, gl, bl = (srgb_to_linear(c) for c in rgb)
    return (
        _MELANOPIC_SRGB_WEIGHTS[0] * rl
        + _MELANOPIC_SRGB_WEIGHTS[1] * gl
        + _MELANOPIC_SRGB_WEIGHTS[2] * bl
    )


def estimate_ocular_medi(
    matrix: Matrix,
    backlight_pct: float = 60.0,
    viewing_distance_cm: float = 60.0,
    screen_diagonal_in: float = 24.0,
    peak_nits: float = 250.0,
    content_apl: float = 0.75,
    observer_age: int = 32,
) -> dict:
    """Estimate eye-level Melanopic EDI (lux) using display photometry, solid angle & CIE 203 age.

    Based on CIE S 026:2018, CIE 203:2012 / Pokorny et al. (1987), and Brown et al. (PLOS Biology 2022):
      E_v,eye      = (L_eff * A_screen) / d^2
      mEDI_corneal = E_v,eye * mDER
      mEDI_retinal = mEDI_corneal * k_mel(observer_age)

    Returns corneal & age-adjusted retinal mEDI lux and compliance against the 10 lux pre-bedtime ceiling.
    """
    diag_m = max(0.25, float(screen_diagonal_in)) * 0.0254
    # 16:9 aspect area = (16*9 / 337) * diag^2
    area_m2 = (144.0 / 337.0) * (diag_m ** 2)
    dist_m = max(0.25, float(viewing_distance_cm) / 100.0)
    bri_factor = max(0.08, min(1.0, float(backlight_pct) / 100.0))

    out_white = apply_matrix(matrix, (1.0, 1.0, 1.0))
    out_black = apply_matrix(matrix, (0.0, 0.0, 0.0))
    surface_rgb = out_white if sum(out_white) >= sum(out_black) else out_black

    rl, gl, bl = (srgb_to_linear(c) for c in surface_rgb)
    rel_photopic = (
        _PHOTOPIC_SRGB_WEIGHTS[0] * rl
        + _PHOTOPIC_SRGB_WEIGHTS[1] * gl
        + _PHOTOPIC_SRGB_WEIGHTS[2] * bl
    )
    mder = melanopic_der(surface_rgb)
    apl = max(0.05, min(1.0, float(content_apl)))
    eff_nits = max(0.0, float(peak_nits)) * bri_factor * rel_photopic * apl

    eye_photopic_lux = (eff_nits * area_m2) / (dist_m ** 2)
    ocular_medi_lux = eye_photopic_lux * mder
    k_age = age_melanopic_correction(int(observer_age))
    retinal_medi_lux = ocular_medi_lux * k_age

    return {
        "effective_nits": round(eff_nits, 1),
        "eye_photopic_lux": round(eye_photopic_lux, 2),
        "ocular_medi_lux": round(ocular_medi_lux, 2),
        "observer_age": int(observer_age),
        "age_correction_factor": k_age,
        "retinal_medi_lux": round(retinal_medi_lux, 2),
        "brown_evening_compliant": retinal_medi_lux <= 10.0,
        "brown_sleep_compliant": retinal_medi_lux <= 1.0,
    }


def optimize_melanopic_pareto(
    min_apca_lc: float = 70.0,
    target_j_hk: float = 76.0,
    backlight_pct: float = 40.0,
    viewing_distance_cm: float = 60.0,
    screen_diagonal_in: float = 24.0,
    observer_age: int = 32,
    color_science: str = "cam16_hk",
) -> dict:
    """3-primary RGB melanopic Pareto optimizer under APCA contrast and CAM16 H-K lightness constraints.

    Because standard 3-primary sRGB monitors tie L/M/S cone coordinates uniquely without silent-substitution
    degrees of freedom (unlike 4+ primary lab displays), exploits Helmholtz-Kohlrausch brightness equivalence
    (J_hk) to minimize CIE S 026 retinal mEDI while guaranteeing readable |APCA Lc| and apparent J_hk.
    """
    best = None
    best_lux = float("inf")
    sci = color_science if color_science in ("classic", "bradford", "cam16_hk") else "cam16_hk"

    # Fast deterministic coarse grid over (kelvin, desaturation, white_ceiling)
    for k_val in (2100.0, 2400.0, 2700.0, 3000.0, 3400.0, 3800.0, 4200.0):
        for desat in (0.45, 0.60, 0.75, 0.90):
            for ceil in (0.70, 0.78, 0.86, 0.92):
                m = paper_matrix(
                    kelvin=k_val,
                    desaturation=desat,
                    black_floor=0.08,
                    white_ceiling=ceil,
                    contrast=1.05,
                    luminance=1.0,
                    color_science=sci,
                )
                erg = analyze_matrix(m)
                if abs(erg["apca_lc"]) < float(min_apca_lc):
                    continue
                j_hk = srgb_to_cam16_hk(erg["white_rgb"])["J_hk"]
                if j_hk < float(target_j_hk) - 3.0:
                    continue
                medi = estimate_ocular_medi(
                    m,
                    backlight_pct=backlight_pct,
                    viewing_distance_cm=viewing_distance_cm,
                    screen_diagonal_in=screen_diagonal_in,
                    observer_age=observer_age,
                )
                lux = float(medi["retinal_medi_lux"])
                if lux < best_lux:
                    best_lux = lux
                    best = {
                        "matrix": m,
                        "params": {
                            "kelvin": int(k_val),
                            "desaturation": desat,
                            "black_floor": 0.08,
                            "white_ceiling": ceil,
                            "contrast": 1.05,
                        },
                        "apca_lc": erg["apca_lc"],
                        "j_hk": j_hk,
                        "melanopic_der": erg["melanopic_der"],
                        "retinal_medi_lux": lux,
                        "brown_evening_compliant": medi["brown_evening_compliant"],
                        "three_primary_bound_note": (
                            "Exact chromaticity-invariant silent substitution requires >=4 primaries; "
                            "matrix minimizes retinal mEDI via H-K perceived lightness equivalence on 3-primary sRGB."
                        ),
                    }

    if best is None:
        # Fallback if aggressive targets leave no feasible point: highest contrast warm matrix
        m = preset("amber_candle", color_science=sci)
        erg = analyze_matrix(m)
        medi = estimate_ocular_medi(
            m, backlight_pct=backlight_pct, viewing_distance_cm=viewing_distance_cm,
            screen_diagonal_in=screen_diagonal_in, observer_age=observer_age,
        )
        best = {
            "matrix": m,
            "params": dict(PRESET_VALUES["amber_candle"]),
            "apca_lc": erg["apca_lc"],
            "j_hk": srgb_to_cam16_hk(erg["white_rgb"])["J_hk"],
            "melanopic_der": erg["melanopic_der"],
            "retinal_medi_lux": medi["retinal_medi_lux"],
            "brown_evening_compliant": medi["brown_evening_compliant"],
            "three_primary_bound_note": "Fallback to amber_candle; relax target_j_hk or min_apca_lc for broader Pareto set.",
        }
    return best


def _rgb_hex(rgb: Tuple[float, float, float]) -> str:
    return "#%02X%02X%02X" % tuple(max(0, min(255, round(c * 255))) for c in rgb)


def analyze_matrix(matrix: Matrix) -> dict:
    """Evaluate perceptual ergonomics, APCA contrast, halation, and melanopic metrics."""
    out_black = apply_matrix(matrix, (0.0, 0.0, 0.0))
    out_white = apply_matrix(matrix, (1.0, 1.0, 1.0))
    out_gray = apply_matrix(matrix, (0.5, 0.5, 0.5))

    # APCA treats arg0 as text, arg1 as background: black input = text in light mode,
    # white input = background in light mode. In dark mode, APCA polarity flips naturally!
    lc = apca_contrast(out_black, out_white)
    abs_lc = abs(lc)
    wcag = wcag2_contrast_ratio(out_black, out_white)

    # Melanopic impact is governed primarily by the bright background surface
    bg_rgb = out_white if sum(out_white) >= sum(out_black) else out_black
    mder = melanopic_der(bg_rgb)
    mel_stim = melanopic_stimulus(bg_rgb)
    mel_reduction_pct = max(0.0, min(100.0, (1.0 - mel_stim) * 100.0))

    if abs_lc < 45.0:
        comfort_grade = "low_contrast"
    elif abs_lc > 98.0:
        comfort_grade = "halation_risk"
    elif 65.0 <= abs_lc <= 95.0:
        comfort_grade = "optimal_reading"
    else:
        comfort_grade = "comfortable"

    return {
        "black_rgb": tuple(round(c, 4) for c in out_black),
        "white_rgb": tuple(round(c, 4) for c in out_white),
        "gray_rgb": tuple(round(c, 4) for c in out_gray),
        "black_hex": _rgb_hex(out_black),
        "white_hex": _rgb_hex(out_white),
        "apca_lc": round(lc, 1),
        "wcag2_ratio": round(wcag, 2),
        "melanopic_der": round(mder, 3),
        "melanopic_stimulus_pct": round(mel_stim * 100.0, 1),
        "melanopic_reduction_pct": round(mel_reduction_pct, 1),
        "achromatic": is_achromatic(matrix),
        "comfort_grade": comfort_grade,
    }


def adaptive_paper_matrix(
    night_blend: float,
    day_params: dict | None = None,
    night_params: dict | None = None,
    color_science: str = "classic",
    night_dim_matrix: bool = False,
    melatonin_blend: float = 0.0,
) -> Matrix:
    """Compute smoothly blended circadian matrix for twilight blend `night_blend` in [0, 1]
    and optional Brown et al. pre-bedtime `melatonin_blend` in [0, 1]."""
    t = _clamp(night_blend, 0.0, 1.0)
    m_t = _clamp(melatonin_blend, 0.0, 1.0)
    dp = dict(day_params or PRESET_VALUES["paper"])
    np_ = dict(night_params or PRESET_VALUES["nightpaper"])

    kelvin = dp.get("kelvin", 4400) + (np_.get("kelvin", 3200) - dp.get("kelvin", 4400)) * t
    desat = dp.get("desaturation", 0.65) + (np_.get("desaturation", 0.60) - dp.get("desaturation", 0.65)) * t
    floor = dp.get("black_floor", 0.10) + (np_.get("black_floor", 0.07) - dp.get("black_floor", 0.10)) * t
    ceiling = dp.get("white_ceiling", 0.90) + (np_.get("white_ceiling", 0.72) - dp.get("white_ceiling", 0.90)) * t
    contrast = dp.get("contrast", 1.04) + (np_.get("contrast", 1.05) - dp.get("contrast", 1.04)) * t

    day_lum = dp.get("luminance", 1.0)
    night_lum = np_.get("luminance", 0.85 if night_dim_matrix else 0.85)
    luminance = day_lum + (night_lum - day_lum) * t

    if m_t > 0.0:
        # Smoothly blend toward 2200 K amber_candle + gentle dimming for <=10 mEDI lux protection
        kelvin = kelvin + (2200.0 - kelvin) * m_t
        desat = desat + (0.75 - desat) * m_t
        ceiling = ceiling + (0.72 - ceiling) * m_t
        luminance = luminance + (0.78 - luminance) * m_t

    return paper_matrix(
        kelvin=kelvin,
        desaturation=desat,
        black_floor=floor,
        white_ceiling=ceiling,
        contrast=contrast,
        luminance=luminance,
        color_science=color_science,
    )


PRESET_VALUES: Dict[str, dict] = {
    "paper": {"kelvin": 4400, "desaturation": 0.65, "black_floor": 0.10, "white_ceiling": 0.90, "contrast": 1.04},
    "sepia": {"kelvin": 3600, "desaturation": 0.70, "black_floor": 0.12, "white_ceiling": 0.86, "contrast": 1.05},
    "warm_reading": {"kelvin": 3000, "desaturation": 0.55, "black_floor": 0.12, "white_ceiling": 0.84, "contrast": 1.06},
    "eink": {"kelvin": 6500, "desaturation": 1.00, "black_floor": 0.08, "white_ceiling": 0.92, "contrast": 1.04},
    "eink_warm": {"kelvin": 4000, "desaturation": 1.00, "black_floor": 0.08, "white_ceiling": 0.90, "contrast": 1.04},
    "amber_candle": {"kelvin": 2200, "desaturation": 0.75, "black_floor": 0.08, "white_ceiling": 0.82, "contrast": 1.05},
    "nightpaper": {"kelvin": 3200, "desaturation": 0.60, "black_floor": 0.07, "white_ceiling": 0.72, "contrast": 1.05, "luminance": 0.85},
    "inverted_paper": {"kelvin": 4400, "desaturation": 0.20, "black_floor": 0.10, "white_ceiling": 0.90},
}

PRESETS = (
    "paper",
    "sepia",
    "eink",
    "warm_reading",
    "eink_warm",
    "amber_candle",
    "nightpaper",
    "inverted_paper",
    "custom",
    "off",
)


def preset(name: str, color_science: str = "classic"):
    """Named presets."""
    name = name.lower()
    if name in ("off", "identity", "none"):
        return identity()
    if name in ("paper", "sepia", "eink", "warm_reading", "eink_warm", "amber_candle", "nightpaper"):
        return paper_matrix(**PRESET_VALUES[name], color_science=color_science)
    if name == "inverted_paper":
        return inverted_paper_matrix(**PRESET_VALUES["inverted_paper"])
    if name == "custom":
        from . import config
        cfg = config.load()
        sci = cfg.get("color_science", color_science)
        if cfg.get("invert_luminance", False) or cfg.get("preset") == "inverted_paper":
            return inverted_paper_matrix(
                kelvin=cfg.get("kelvin", 4400),
                desaturation=cfg.get("desaturation", 0.20),
                black_floor=cfg.get("black_floor", 0.10),
                white_ceiling=cfg.get("white_ceiling", 0.90),
            )
        return paper_matrix(
            kelvin=cfg.get("kelvin", 4400),
            desaturation=cfg.get("desaturation", 0.65),
            black_floor=cfg.get("black_floor", 0.10),
            white_ceiling=cfg.get("white_ceiling", 0.90),
            contrast=cfg.get("contrast", 1.04),
            color_science=sci,
        )
    raise ValueError(f"unknown preset: {name!r}")


__all__ = [
    "identity",
    "tint_gains",
    "kelvin_to_rgb",
    "srgb_to_linear",
    "linear_to_srgb",
    "cct_to_xy",
    "xy_to_xyz",
    "bradford_cat_matrix",
    "bradford_srgb_matrix",
    "bradford_paper_matrix",
    "srgb_to_cam16_hk",
    "cam16_hk_paper_matrix",
    "lens_optical_density",
    "age_melanopic_correction",
    "adaptive_paper_matrix",
    "lerp_matrix",
    "ease",
    "apply_matrix",
    "is_achromatic",
    "srgb_to_apca_y",
    "apca_contrast",
    "wcag2_contrast_ratio",
    "melanopic_der",
    "melanopic_stimulus",
    "estimate_ocular_medi",
    "optimize_melanopic_pareto",
    "analyze_matrix",
    "paper_matrix",
    "inverted_paper_matrix",
    "preset",
    "PRESET_VALUES",
    "PRESETS",
    "LUMA_WEIGHTS",
]


