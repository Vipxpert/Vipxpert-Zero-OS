# /vipxpert_minimal_os/src/scenes/savers/__init__.py
import ctypes
import os

_RUST_SCENES_LIB = None
_RUST_SCENES_PROBED = False


def get_rust_scenes_lib():
    """Single-source DRY loader for bin/libvip_scenes_fast.so (Rust 3D, Rain Pond, Grass & Starfield engines)."""
    global _RUST_SCENES_LIB, _RUST_SCENES_PROBED
    if _RUST_SCENES_PROBED:
        return _RUST_SCENES_LIB
    _RUST_SCENES_PROBED = True
    so_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "bin", "libvip_scenes_fast.so"))
    if not os.path.exists(so_path):
        return None
    try:
        lib = ctypes.CDLL(so_path)
        lib.render_cube3d_1bit.argtypes = [
            ctypes.c_int32, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_uint8, ctypes.c_char_p,
        ]
        lib.render_cube3d_1bit.restype = None

        lib.render_windy_grass_1bit.argtypes = [
            ctypes.c_double, ctypes.c_double, ctypes.c_int32,
            ctypes.POINTER(ctypes.c_double), ctypes.c_size_t, ctypes.c_double, ctypes.c_char_p,
        ]
        lib.render_windy_grass_1bit.restype = None

        lib.render_starfield_1bit.argtypes = [
            ctypes.POINTER(ctypes.c_double), ctypes.c_size_t,
            ctypes.c_double, ctypes.c_double, ctypes.c_double,
            ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_size_t), ctypes.c_size_t,
            ctypes.c_double, ctypes.c_double, ctypes.c_uint64, ctypes.c_char_p,
        ]
        lib.render_starfield_1bit.restype = None

        lib.render_rain_pond_l8.argtypes = [
            ctypes.POINTER(ctypes.c_double), ctypes.c_size_t, ctypes.c_uint8,
            ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_size_t), ctypes.c_size_t, ctypes.c_double,
            ctypes.POINTER(ctypes.c_double), ctypes.c_size_t, ctypes.c_uint8,
            ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_size_t), ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_size_t), ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_double), ctypes.c_size_t, ctypes.c_uint8,
            ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
            ctypes.c_double, ctypes.c_double, ctypes.c_uint64, ctypes.c_char_p,
        ]
        lib.render_rain_pond_l8.restype = None

        if hasattr(lib, "dock_downsample_24x18_to_16x12"):
            lib.dock_downsample_24x18_to_16x12.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            lib.dock_downsample_24x18_to_16x12.restype = None
            lib.dock_begin_gray_l8.argtypes = [ctypes.POINTER(ctypes.c_int32), ctypes.c_size_t, ctypes.c_char_p]
            lib.dock_begin_gray_l8.restype = None
            lib.dock_blit_patch_l8.argtypes = [
                ctypes.c_int32, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32, ctypes.c_char_p, ctypes.c_char_p,
            ]
            lib.dock_blit_patch_l8.restype = None

        if hasattr(lib, "blend_transition_1bit"):
            lib.blend_transition_1bit.argtypes = [
                ctypes.c_int32, ctypes.c_double, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
            ]
            lib.blend_transition_1bit.restype = None
            lib.resize_l8_box.argtypes = [
                ctypes.c_char_p, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_char_p,
            ]
            lib.resize_l8_box.restype = None
            lib.render_analog_clock_1bit.argtypes = [
                ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_uint8, ctypes.c_char_p,
            ]
            lib.render_analog_clock_1bit.restype = None

        if hasattr(lib, "step_bounce_1bit"):
            lib.step_bounce_1bit.argtypes = [
                ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
                ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
                ctypes.c_int32, ctypes.c_int32,
                ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_double),
                ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_int32),
                ctypes.c_double, ctypes.c_char_p,
            ]
            lib.step_bounce_1bit.restype = ctypes.c_int32
            lib.render_power_wave_1bit.argtypes = [
                ctypes.POINTER(ctypes.c_double), ctypes.c_size_t, ctypes.c_char_p,
            ]
            lib.render_power_wave_1bit.restype = None
            lib.render_mic_bins_1bit.argtypes = [
                ctypes.POINTER(ctypes.c_int32), ctypes.c_size_t, ctypes.c_int32,
                ctypes.c_uint8, ctypes.c_double, ctypes.c_double, ctypes.c_char_p,
            ]
            lib.render_mic_bins_1bit.restype = None
            lib.render_ir_logic_1bit.argtypes = [
                ctypes.POINTER(ctypes.c_int32), ctypes.c_size_t,
                ctypes.c_int32, ctypes.c_int32, ctypes.c_char_p,
            ]
            lib.render_ir_logic_1bit.restype = None
            lib.render_ble_radar_1bit.argtypes = [
                ctypes.c_int32, ctypes.c_double,
                ctypes.POINTER(ctypes.c_double), ctypes.c_size_t, ctypes.c_char_p,
            ]
            lib.render_ble_radar_1bit.restype = None

        if hasattr(lib, "render_pitch_silk_1bit"):
            lib.render_pitch_silk_1bit.argtypes = [
                ctypes.c_char_p, ctypes.POINTER(ctypes.c_double),
                ctypes.c_double, ctypes.c_double, ctypes.c_int32, ctypes.c_uint8,
                ctypes.c_int32, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32,
                ctypes.c_int32, ctypes.POINTER(ctypes.c_int32), ctypes.c_size_t,
            ]
            lib.render_pitch_silk_1bit.restype = ctypes.c_size_t
            lib.ir_parse_pulses.argtypes = [
                ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_int32), ctypes.c_size_t,
            ]
            lib.ir_parse_pulses.restype = ctypes.c_size_t
            lib.ir_decode_protocol.argtypes = [
                ctypes.POINTER(ctypes.c_int32), ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t,
            ]
            lib.ir_decode_protocol.restype = ctypes.c_size_t
            lib.ir_clean_and_normalize.argtypes = [
                ctypes.POINTER(ctypes.c_int32), ctypes.c_size_t, ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_int32), ctypes.c_size_t,
            ]
            lib.ir_clean_and_normalize.restype = ctypes.c_size_t
            lib.ir_tokens_fuzzy_match.argtypes = [
                ctypes.POINTER(ctypes.c_int32), ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_int32), ctypes.c_size_t,
                ctypes.c_double, ctypes.c_int32,
            ]
            lib.ir_tokens_fuzzy_match.restype = ctypes.c_uint8

        if hasattr(lib, "apply_bayer_pill_dissolve_1bit"):
            lib.apply_bayer_pill_dissolve_1bit.argtypes = [
                ctypes.c_char_p, ctypes.c_int32, ctypes.c_int32,
                ctypes.c_int32, ctypes.c_int32, ctypes.c_int32,
            ]
            lib.apply_bayer_pill_dissolve_1bit.restype = None

        if hasattr(lib, "reconstruct_pwm_luma_l8"):
            lib.reconstruct_pwm_luma_l8.argtypes = [
                ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
            ]
            lib.reconstruct_pwm_luma_l8.restype = None
            lib.scroll_v_transition_1bit.argtypes = [
                ctypes.c_int32, ctypes.c_int32, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
            ]
            lib.scroll_v_transition_1bit.restype = None
        _RUST_SCENES_LIB = lib
    except Exception:
        _RUST_SCENES_LIB = None
    return _RUST_SCENES_LIB
