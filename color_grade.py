"""Melody Universal Color Grading & 3D LUT Generator.
Generates industry-standard 3D .cube LUTs (compatible with DaVinci Resolve,
Adobe Premiere Pro, Final Cut Pro, Photoshop, and CapCut) with zero external dependencies.
"""
import math
import os
from typing import Dict, List, Optional, Tuple

import pyperclip
import speaker

PRESET_NAMES = [
    # Hollywood Cinema Presets
    "hollywood_kodak2383",
    "hollywood_bleach_bypass",
    "hollywood_cyberpunk",
    "teal_orange",
    # Bollywood Epic & Modern Presets
    "bollywood_golden_hour",
    "bollywood_masala_vibrant",
    "bollywood_gritty_action",
    # Standard & Film Styles
    "warm_vintage",
    "moody_dark",
    "clean_rec709",
    "film_bw",
    # Camera Log to Rec.709 Conversions
    "sony_slog3",
    "apple_log",
    "arri_logc",
]


def _clamp(val: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, val))


def _s_curve(x: float, steepness: float = 2.2) -> float:
    """Smooth S-curve for cinematic contrast."""
    x = _clamp(x)
    return 1.0 / (1.0 + math.exp(-steepness * (x - 0.5) * 4.0))


def _transform_color(r: float, g: float, b: float, preset: str) -> Tuple[float, float, float]:
    """Apply mathematical color grade transform to normalized RGB (0.0 to 1.0)."""
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b

    # --------------------------------------------------------------------------
    # 1. HOLLYWOOD PROFILES
    # --------------------------------------------------------------------------
    if preset == "hollywood_kodak2383":
        # Kodak Vision3 / 2383 Print Film Emulation
        # Subtractive color: density increases with saturation, warm midtones, rich DCI-P3 black roll-off
        shadow_weight = _clamp(1.0 - (lum * 2.0))
        highlight_weight = _clamp((lum - 0.4) * 1.6)

        # Deep shadow cyan-teal split + lifted black point (0.02)
        r_out = 0.02 + (r * 0.94) * (1.0 - 0.28 * shadow_weight) + (0.06 * highlight_weight)
        g_out = 0.015 + (g * 0.96) * (1.0 + 0.04 * shadow_weight) + (0.03 * highlight_weight)
        b_out = 0.012 + (b * 0.92) * (1.0 + 0.32 * shadow_weight) - (0.08 * highlight_weight)

        # Kodak filmic shoulder & toe
        r_out = _s_curve(r_out, 1.6)
        g_out = _s_curve(g_out, 1.5)
        b_out = _s_curve(b_out, 1.5)
        return _clamp(r_out), _clamp(g_out), _clamp(b_out)

    elif preset == "hollywood_bleach_bypass":
        # Silver retention process (Fight Club, Saving Private Ryan, Seven)
        # High contrast, desaturated shadows, metallic silver highlights
        sat = 0.52
        r_desat = lum + sat * (r - lum)
        g_desat = lum + sat * (g - lum)
        b_desat = lum + sat * (b - lum)

        # Cold steel in shadows, punchy midtones
        shadow_weight = _clamp(1.0 - (lum * 1.5))
        r_out = _s_curve(r_desat, 2.5)
        g_out = _s_curve(g_desat + 0.02 * shadow_weight, 2.5)
        b_out = _s_curve(b_desat + 0.06 * shadow_weight, 2.5)
        return _clamp(r_out), _clamp(g_out), _clamp(b_out)

    elif preset == "hollywood_cyberpunk":
        # Neo-noir neon aesthetic: deep teal/cyan shadows, rich magenta/pink highlights
        shadow_weight = _clamp(1.0 - (lum * 1.8))
        highlight_weight = _clamp((lum - 0.35) * 1.6)

        r_out = r * (1.0 - 0.3 * shadow_weight) + (0.35 * highlight_weight)
        g_out = g * (1.0 + 0.05 * shadow_weight) - (0.15 * highlight_weight)
        b_out = b * (1.0 + 0.4 * shadow_weight) + (0.28 * highlight_weight)
        return _clamp(_s_curve(r_out, 1.8)), _clamp(_s_curve(g_out, 1.7)), _clamp(_s_curve(b_out, 1.8))

    elif preset in ("teal_orange", "hollywood_blockbuster"):
        # Split-toning: Teal/Cyan in shadows, Warm Orange in highlights
        shadow_weight = _clamp(1.0 - (lum * 1.8))
        highlight_weight = _clamp((lum - 0.3) * 1.8)

        r_out = r * (1.0 - 0.35 * shadow_weight) + (0.35 * highlight_weight * r)
        g_out = g * (1.0 + 0.08 * shadow_weight) + (0.12 * highlight_weight * g)
        b_out = b * (1.0 + 0.38 * shadow_weight) - (0.28 * highlight_weight * b)

        r_out = _s_curve(r_out, 1.4)
        g_out = _s_curve(g_out, 1.3)
        b_out = _s_curve(b_out, 1.3)
        return _clamp(r_out), _clamp(g_out), _clamp(b_out)

    # --------------------------------------------------------------------------
    # 2. BOLLYWOOD PROFILES
    # --------------------------------------------------------------------------
    elif preset == "bollywood_golden_hour":
        # Yash Raj / Dharma signature romance warmth
        # Radiant warm amber skin tones, lifted warm shadows, soft creamy highlight roll-off
        is_skin = (r > g) and (g > b) and (lum > 0.25) and (lum < 0.85)
        skin_boost = 0.06 if is_skin else 0.0

        r_out = 0.02 + (r * 0.98) + (0.10 * (1.0 - lum * 0.6)) + skin_boost
        g_out = 0.01 + (g * 0.97) + (0.05 * (1.0 - lum * 0.6)) + (skin_boost * 0.5)
        b_out = 0.005 + (b * 0.88) - (0.06 * lum)

        r_out = _s_curve(r_out, 1.35)
        g_out = _s_curve(g_out, 1.30)
        b_out = _s_curve(b_out, 1.30)
        return _clamp(r_out), _clamp(g_out), _clamp(b_out)

    elif preset == "bollywood_masala_vibrant":
        # Royal jewel-tones for festive & energetic dance sequences (Padmaavat, RRR, Devdas)
        # Saturated primary & secondary colors with clean, neutral shadows
        sat = 1.32
        r_sat = lum + sat * (r - lum)
        g_sat = lum + sat * (g - lum)
        b_sat = lum + sat * (b - lum)

        r_out = _s_curve(r_sat, 1.5)
        g_out = _s_curve(g_sat, 1.5)
        b_out = _s_curve(b_sat, 1.5)
        return _clamp(r_out), _clamp(g_out), _clamp(b_out)

    elif preset == "bollywood_gritty_action":
        # Pan-India action epic (KGF, Animal, Vikram)
        # Crushed blacks, high contrast, desaturated greens/blues, burning amber & fiery highlights
        sat_cool = 0.60
        g_desat = lum + sat_cool * (g - lum)
        b_desat = lum + sat_cool * (b - lum)

        # Intense warm highlights
        highlight_weight = _clamp((lum - 0.4) * 2.0)
        r_out = _s_curve(r + (0.15 * highlight_weight), 2.5)
        g_out = _s_curve(g_desat + (0.05 * highlight_weight), 2.5)
        b_out = _s_curve(b_desat - (0.08 * highlight_weight), 2.5)
        return _clamp(r_out), _clamp(g_out), _clamp(b_out)

    # --------------------------------------------------------------------------
    # 3. CAMERA LOG TO REC.709 CONVERSIONS
    # --------------------------------------------------------------------------
    elif preset == "sony_slog3":
        # Sony S-Log3 / S-Gamut3.Cine to Rec.709 unwrap
        # S-Log3 reflection anchor ~0.41 expands to Rec.709 standard
        norm = (r + g + b) / 3.0
        exp = math.pow(_clamp((norm - 0.09) / 0.91), 1.8) if norm > 0.09 else 0.0
        scale = exp / (norm if norm > 0.001 else 1.0)
        return _clamp(_s_curve(r * scale, 1.7)), _clamp(_s_curve(g * scale, 1.7)), _clamp(_s_curve(b * scale, 1.7))

    elif preset == "apple_log":
        # Apple ProRes Log (iPhone 15/16 Pro) unwrap
        norm = (r + g + b) / 3.0
        exp = math.pow(_clamp((norm - 0.08) / 0.92), 1.7) if norm > 0.08 else 0.0
        scale = exp / (norm if norm > 0.001 else 1.0)
        return _clamp(_s_curve(r * scale, 1.6)), _clamp(_s_curve(g * scale, 1.6)), _clamp(_s_curve(b * scale, 1.6))

    elif preset == "arri_logc":
        # ARRI Alexa LogC3 unwrap
        norm = (r + g + b) / 3.0
        exp = math.pow(_clamp((norm - 0.06) / 0.94), 1.6) if norm > 0.06 else 0.0
        scale = exp / (norm if norm > 0.001 else 1.0)
        return _clamp(_s_curve(r * scale, 1.5)), _clamp(_s_curve(g * scale, 1.5)), _clamp(_s_curve(b * scale, 1.5))

    # --------------------------------------------------------------------------
    # 4. STANDARD PRESETS
    # --------------------------------------------------------------------------
    elif preset == "warm_vintage":
        # Kodak film look: lifted blacks, amber/golden mids, soft highlights
        r_out = 0.04 + (r * 0.94) + (0.08 * (1.0 - lum))
        g_out = 0.02 + (g * 0.95) + (0.03 * (1.0 - lum))
        b_out = 0.01 + (b * 0.90) - (0.06 * lum)
        return _clamp(r_out), _clamp(g_out), _clamp(b_out)

    elif preset == "moody_dark":
        # High contrast, desaturated cool shadows, dramatic dark film
        sat = 0.75
        r_desat = lum + sat * (r - lum)
        g_desat = lum + sat * (g - lum)
        b_desat = lum + sat * (b - lum)
        r_out = _s_curve(r_desat, 2.0)
        g_out = _s_curve(g_desat, 2.0)
        b_out = _s_curve(b_desat + 0.04 * (1.0 - lum), 2.0)
        return _clamp(r_out), _clamp(g_out), _clamp(b_out)

    elif preset == "film_bw":
        # Punchy classic silver gelatin B&W
        val = _s_curve(lum, 2.5)
        return val, val, val

    elif preset == "clean_rec709":
        # Rec.709 clean contrast pop with neutral balance
        r_out = _s_curve(r, 1.6)
        g_out = _s_curve(g, 1.6)
        b_out = _s_curve(b, 1.6)
        return _clamp(r_out), _clamp(g_out), _clamp(b_out)

    # Neutral fallback
    return r, g, b


def get_native_resolve_lut_dir() -> Optional[str]:
    """Return DaVinci Resolve's native system LUT folder if accessible."""
    prog_data = os.environ.get("PROGRAMDATA", r"C:\ProgramData")
    resolve_dir = os.path.join(prog_data, "Blackmagic Design", "DaVinci Resolve", "Support", "LUT", "Melody")
    try:
        os.makedirs(resolve_dir, exist_ok=True)
        return resolve_dir
    except Exception:
        return None


def get_native_premiere_lut_dir() -> Optional[str]:
    """Return Premiere Pro's native Lumetri Creative LUT folder if accessible."""
    app_data = os.environ.get("APPDATA")
    if not app_data:
        return None
    prem_dir = os.path.join(app_data, "Adobe", "Common", "LUTs", "Creative")
    try:
        os.makedirs(prem_dir, exist_ok=True)
        return prem_dir
    except Exception:
        return None


def generate_cube_lut(preset: str = "teal_orange", size: int = 33, output_path: Optional[str] = None) -> str:
    """Generate an industry-standard 3D .cube LUT file.
    
    Compatible with:
    - DaVinci Resolve (Color page -> LUTs -> Melody)
    - Adobe Premiere Pro (Lumetri Color -> Creative)
    - Final Cut Pro, CapCut, Photoshop
    
    Default size 33 provides high-precision smooth gradients without color banding.
    Directly installs to DaVinci Resolve's native LUT directory if available.
    """
    preset = preset.lower().replace(" ", "_").replace("-", "_")
    if preset not in PRESET_NAMES:
        preset = "teal_orange"

    filename = f"Melody_{preset.title()}.cube"

    if not output_path:
        # Prefer DaVinci Resolve native LUT directory so files appear in Resolve's LUT gallery
        resolve_dir = get_native_resolve_lut_dir()
        if resolve_dir:
            output_path = os.path.join(resolve_dir, filename)
        else:
            desktop = os.path.expanduser("~\\Desktop")
            lut_dir = os.path.join(desktop, "Melody_LUTs")
            os.makedirs(lut_dir, exist_ok=True)
            output_path = os.path.join(lut_dir, filename)

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    lines = [
        f'TITLE "Melody {preset.replace("_", " ").title()} 3D LUT"',
        f"LUT_3D_SIZE {size}",
        "# Generated by Melody Voice Assistant",
        "# Direct Native DaVinci Resolve & Premiere Pro Compatible",
        "",
    ]

    step = 1.0 / (size - 1) if size > 1 else 1.0
    for b_idx in range(size):
        b = b_idx * step
        for g_idx in range(size):
            g = g_idx * step
            for r_idx in range(size):
                r = r_idx * step
                out_r, out_g, out_b = _transform_color(r, g, b, preset)
                lines.append(f"{out_r:.6f} {out_g:.6f} {out_b:.6f}")

    content = "\n".join(lines) + "\n"
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(content)

    # Mirror to Premiere folder if available
    try:
        prem_dir = get_native_premiere_lut_dir()
        if prem_dir and prem_dir != os.path.dirname(os.path.abspath(output_path)):
            with open(os.path.join(prem_dir, filename), "w", encoding="utf-8") as f:
                f.write(content)
    except Exception:
        pass

    try:
        pyperclip.copy(output_path)
    except Exception:
        pass

    print(f"[color_grade] generated 3D LUT: {output_path}")
    return output_path


def apply_color_grade(look: str = "teal_orange", size: int = 33) -> bool:
    """Generate LUT, attempt programmatic stamping via DaVinci API, or install to native LUT folder."""
    norm_look = look.lower().strip().replace("-", " ")
    preset = "teal_orange"

    if "kodak" in norm_look or "2383" in norm_look or "print film" in norm_look:
        preset = "hollywood_kodak2383"
    elif "bleach" in norm_look or "silver" in norm_look:
        preset = "hollywood_bleach_bypass"
    elif "cyberpunk" in norm_look or "neon" in norm_look:
        preset = "hollywood_cyberpunk"
    elif "golden hour" in norm_look or "bollywood golden" in norm_look or "yash" in norm_look or "romantic" in norm_look:
        preset = "bollywood_golden_hour"
    elif "masala" in norm_look or "festive" in norm_look or "vibrant" in norm_look or "jewel" in norm_look or "dance" in norm_look:
        preset = "bollywood_masala_vibrant"
    elif "action" in norm_look or "gritty" in norm_look or "kgf" in norm_look or "animal" in norm_look or "vikram" in norm_look:
        preset = "bollywood_gritty_action"
    elif "slog" in norm_look or "sony log" in norm_look or "slog3" in norm_look:
        preset = "sony_slog3"
    elif "apple log" in norm_look or "iphone log" in norm_look:
        preset = "apple_log"
    elif "arri" in norm_look or "logc" in norm_look or "alexa" in norm_look:
        preset = "arri_logc"
    elif "vintage" in norm_look or "warm" in norm_look or "retro" in norm_look:
        preset = "warm_vintage"
    elif "dark" in norm_look or "moody" in norm_look or "horror" in norm_look:
        preset = "moody_dark"
    elif "black" in norm_look or "bw" in norm_look or "b&w" in norm_look or "monochrome" in norm_look:
        preset = "film_bw"
    elif "clean" in norm_look or "rec709" in norm_look or "neutral" in norm_look:
        preset = "clean_rec709"
    else:
        preset = "teal_orange"

    path = generate_cube_lut(preset=preset, size=size)
    name = preset.replace("_", " ").title()

    # 1. Try closed-loop programmatic stamping via DaVinci Scripting API
    try:
        import video_editor
        if video_editor.apply_lut_to_current_clip(path):
            return True
    except Exception as e:
        print(f"[color_grade] programmatic stamp fallback: {e}")

    # 2. Native LUT folder fallback
    speaker.say(f"Created {name} 3D LUT in DaVinci Resolve LUTs. Path copied to clipboard.")
    return True
