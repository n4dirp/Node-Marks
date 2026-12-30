"""Provide the GPU primitives the Node Marks overlay buttons need.

A single SDF rounded-rect fill shader (shared signed-distance helper,
cached quad batches) plus blf text — the small subset of GPU drawing
the button row requires.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import lru_cache
from math import floor
from typing import Any

import blf
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix

GPUStageInterfaceInfo = gpu.types.GPUStageInterfaceInfo
GPUShaderCreateInfo = gpu.types.GPUShaderCreateInfo

_FILL_SDF_SHADER: gpu.types.GPUShader | None = None
_BORDER_SDF_SHADER: gpu.types.GPUShader | None = None
_VARYING_FILL_SHADER: gpu.types.GPUShader | None = None
_TINTED_IMAGE_SHADER: gpu.types.GPUShader | None = None
_HORIZONTAL_FADE_SHADER: gpu.types.GPUShader | None = None
_BATCH_CACHE: dict[tuple, Any] = {}
_TINTED_IMAGE_BATCH_CACHE: dict[float, Any] = {}
_HORIZONTAL_FADE_BATCH: Any = None

_SD_ROUND_RECT_SRC = """
float sdRoundRect(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - b + vec2(r);
    return min(max(q.x, q.y), 0.0) + length(max(q, 0.0)) - r;
}
"""

_FILL_VERT_SRC = """
void main() {
    vUv = uv;
    gl_Position = ModelViewProjectionMatrix * vec4(pos, 1.0);
}
"""

_FILL_FRAG_SRC = (
    _SD_ROUND_RECT_SRC
    + """void main() {
    float dist = sdRoundRect(vUv, halfSize, radius);
    float alpha = 1.0 - smoothstep(0.0, 1.0, dist);
    fragColor = vec4(color.rgb, color.a * alpha);
}
"""
)

_TINTED_IMAGE_FRAG_SRC = """
void main() {
    float icon_alpha = texture(image, vUv).a;
    fragColor = vec4(color.rgb, color.a * icon_alpha);
}
"""

_HORIZONTAL_FADE_FRAG_SRC = """
void main() {
    float ramp = mix(1.0 - vUv.x, vUv.x, fadeFlip);
    fragColor = vec4(color.rgb, color.a * ramp);
}
"""

_BORDER_FRAG_SRC = (
    _SD_ROUND_RECT_SRC
    + """void main() {
    float bw = min(lineWidth, min(halfSize.x, halfSize.y));
    float r2 = max(0.0, radius - bw);
    float outer = sdRoundRect(vUv, halfSize, radius);
    float inner = sdRoundRect(vUv, halfSize - bw, r2);
    float dist = max(outer, -inner);
    float alpha = 1.0 - smoothstep(0.0, 1.0, dist);
    fragColor = vec4(color.rgb, color.a * alpha);
}
"""
)

# Per-corner variant, where the radius comes from a vec4 of corner radii in
# (TL, TR, BR, BL) order, selected by the sign of the local coordinate. Joined
# chrome rows paint their shared outline and per-button fills through it: the
# row's outer corners round whole while seam corners stay near-square.
_SD_ROUND_RECT_VARYING_SRC = """
float sdRoundRectVarying(vec2 p, vec2 b, vec4 r) {
    float radius = mix(
        mix(r.w, r.z, step(0.0, p.x)),
        mix(r.x, r.y, step(0.0, p.x)),
        step(0.0, p.y)
    );
    vec2 q = abs(p) - b + radius;
    return min(max(q.x, q.y), 0.0) + length(max(q, 0.0)) - radius;
}
"""

_FILL_FRAG_VARYING_SRC = (
    _SD_ROUND_RECT_VARYING_SRC
    + """void main() {
    float dist = sdRoundRectVarying(vUv, halfSize, radii);
    float alpha = 1.0 - smoothstep(0.0, 1.0, dist);
    fragColor = vec4(color.rgb, color.a * alpha);
}
"""
)


def _convert_channel(channel: float) -> float:
    """Convert one sRGB channel value to linear space."""
    return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4


@lru_cache(maxsize=256)
def _srgb_to_linear_cached(color: Sequence[float]) -> tuple[float, float, float, float]:
    """Convert an sRGB color tuple to linear color space (cached per color)."""
    alpha = float(color[3]) if len(color) > 3 else 1.0
    return (_convert_channel(color[0]), _convert_channel(color[1]), _convert_channel(color[2]), alpha)


def _srgb_to_linear(color: Sequence[float]) -> tuple[float, float, float, float]:
    """Convert an sRGB color tuple to linear color space.

    Colors repeat across every primitive in a frame, so the conversion
    (three exponentiations) is cached by color tuple.
    """
    return _srgb_to_linear_cached(tuple(float(channel) for channel in color))


def _push_round_rect(info) -> None:
    """Declare the rounded-rect half-size and radius push constants."""
    info.push_constant("VEC2", "halfSize")
    info.push_constant("FLOAT", "radius")


def _push_border(info) -> None:
    """Declare the rounded-rect constants plus the border's line width."""
    _push_round_rect(info)
    info.push_constant("FLOAT", "lineWidth")


def _push_varying(info) -> None:
    """Declare the per-corner rounded-rect half-size and radii constants."""
    info.push_constant("VEC2", "halfSize")
    info.push_constant("VEC4", "radii")


def _create_quad_shader(name: str, frag_src: str, extras: Callable[[GPUShaderCreateInfo], None]) -> gpu.types.GPUShader:
    """Create a screen-space quad shader using *frag_src*, declaring *extras* on its info.

    *extras* adds the shader's remaining push constants or samplers beyond the
    shared ModelViewProjectionMatrix and color inputs.
    """
    vert_out = GPUStageInterfaceInfo(f"qv_{name}_iface")
    vert_out.smooth("VEC2", "vUv")
    info = GPUShaderCreateInfo()
    info.push_constant("MAT4", "ModelViewProjectionMatrix")
    info.push_constant("VEC4", "color")
    extras(info)
    info.vertex_in(0, "VEC3", "pos")
    info.vertex_in(1, "VEC2", "uv")
    info.vertex_out(vert_out)
    info.fragment_out(0, "VEC4", "fragColor")
    info.vertex_source(_FILL_VERT_SRC)
    info.fragment_source(frag_src)
    shader = gpu.shader.create_from_info(info)
    del vert_out, info
    return shader


def _get_sdf_fill_shader() -> gpu.types.GPUShader:
    """Return the cached rounded-rect fill shader, creating it on first use."""
    global _FILL_SDF_SHADER
    if _FILL_SDF_SHADER is None:
        _FILL_SDF_SHADER = _create_quad_shader("fill", _FILL_FRAG_SRC, _push_round_rect)
    return _FILL_SDF_SHADER


def _get_sdf_border_shader() -> gpu.types.GPUShader:
    """Return the cached rounded-rect border shader, creating it on first use."""
    global _BORDER_SDF_SHADER
    if _BORDER_SDF_SHADER is None:
        _BORDER_SDF_SHADER = _create_quad_shader("border", _BORDER_FRAG_SRC, _push_border)
    return _BORDER_SDF_SHADER


def _get_varying_fill_shader() -> gpu.types.GPUShader:
    """Return the cached per-corner fill shader, creating it on first use."""
    global _VARYING_FILL_SHADER
    if _VARYING_FILL_SHADER is None:
        _VARYING_FILL_SHADER = _create_quad_shader("fill_varying", _FILL_FRAG_VARYING_SRC, _push_varying)
    return _VARYING_FILL_SHADER


def _get_cached_quad_batch(shader: gpu.types.GPUShader, w: float, h: float, pad: float = 2.0) -> Any:
    """Return a cached quad batch centred at the origin for a *w* by *h* rect.

    The quad spans the rect plus *pad* pixels of anti-aliasing slack; the
    caller translates it with the ModelViewProjectionMatrix.
    """
    key = (shader, w, h, pad)
    if key not in _BATCH_CACHE:
        if len(_BATCH_CACHE) >= 128:
            _BATCH_CACHE.clear()
        half_w, half_h = w / 2, h / 2
        cw, ch = half_w + pad, half_h + pad
        data = {
            "pos": [(-cw, -ch, 0.0), (cw, -ch, 0.0), (cw, ch, 0.0), (-cw, ch, 0.0)],
            "uv": [(-half_w, -half_h), (half_w, -half_h), (half_w, half_h), (-half_w, half_h)],
        }
        _BATCH_CACHE[key] = batch_for_shader(shader, "TRIS", data, indices=((0, 1, 2), (2, 3, 0)))
    return _BATCH_CACHE[key]


def _get_horizontal_fade_shader() -> gpu.types.GPUShader:
    """Return the cached shader whose alpha ramps across a rect's width, creating it on first use."""
    global _HORIZONTAL_FADE_SHADER
    if _HORIZONTAL_FADE_SHADER is None:
        _HORIZONTAL_FADE_SHADER = _create_quad_shader(
            "fade", _HORIZONTAL_FADE_FRAG_SRC, lambda info: info.push_constant("FLOAT", "fadeFlip")
        )
    return _HORIZONTAL_FADE_SHADER


def _get_tinted_image_shader() -> gpu.types.GPUShader:
    """Return a texture-sampling shader that tints white-alpha icons with a uniform color."""
    global _TINTED_IMAGE_SHADER
    if _TINTED_IMAGE_SHADER is None:
        _TINTED_IMAGE_SHADER = _create_quad_shader(
            "tinted_image", _TINTED_IMAGE_FRAG_SRC, lambda info: info.sampler(0, "FLOAT_2D", "image")
        )
    return _TINTED_IMAGE_SHADER


def _translated_mvp(tx: float, ty: float) -> Any:
    """Return the current MVP translated so a centred quad lands at (*tx*, *ty*)."""
    base = gpu.matrix.get_projection_matrix() @ gpu.matrix.get_model_view_matrix()
    return base @ Matrix.Translation((tx, ty, 0.0))


def _get_fade_quad_batch(shader: gpu.types.GPUShader) -> Any:
    """Return the cached unit quad with normalized UVs, scaled by the MVP at draw time."""
    global _HORIZONTAL_FADE_BATCH
    if _HORIZONTAL_FADE_BATCH is None:
        _HORIZONTAL_FADE_BATCH = batch_for_shader(
            shader,
            "TRIS",
            {
                "pos": [(-0.5, -0.5, 0.0), (0.5, -0.5, 0.0), (0.5, 0.5, 0.0), (-0.5, 0.5, 0.0)],
                "uv": [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)],
            },
            indices=((0, 1, 2), (2, 3, 0)),
        )
    return _HORIZONTAL_FADE_BATCH


def _draw_horizontal_fade(
    x: float, y: float, width: float, height: float, color: tuple[float, ...], stronger_at_right: bool
) -> None:
    """Draw a rect whose alpha ramps from nothing to the color's alpha across its width.

    The ramp is one interpolated quad rather than stacked strips, so the
    fade stays smooth: overlapping strip edges double-blend into visible
    lines. *stronger_at_right* puts the ramp's full end on the right edge.
    """
    if width <= 0 or height <= 0:
        return
    shader = _get_horizontal_fade_shader()
    base = gpu.matrix.get_projection_matrix() @ gpu.matrix.get_model_view_matrix()
    mvp = (
        base @ Matrix.Translation((x + width / 2.0, y + height / 2.0, 0.0)) @ Matrix.Diagonal((width, height, 1.0, 1.0))
    )
    shader.bind()
    shader.uniform_float("ModelViewProjectionMatrix", mvp)
    shader.uniform_float("color", _srgb_to_linear(color))
    shader.uniform_float("fadeFlip", 1.0 if stronger_at_right else 0.0)
    _get_fade_quad_batch(shader).draw(shader)


def _draw_sdf_round_rect(
    x: float,
    y: float,
    width: float,
    height: float,
    radius: float,
    color: tuple[float, ...],
    shader: gpu.types.GPUShader,
    line_width: float | None = None,
) -> None:
    """Draw a rounded rect through *shader* with its lower-left corner at (*x*, *y*).

    *line_width* is passed to the shader as the stroke width when set.
    """
    if width <= 0 or height <= 0:
        return
    radius = max(0.0, min(radius, width / 2, height / 2))
    half_w, half_h = width / 2, height / 2
    batch = _get_cached_quad_batch(shader, width, height, pad=0.0)
    shader.bind()
    shader.uniform_float("ModelViewProjectionMatrix", _translated_mvp(x + half_w, y + half_h))
    shader.uniform_float("color", _srgb_to_linear(color))
    shader.uniform_float("halfSize", (half_w, half_h))
    shader.uniform_float("radius", radius)
    if line_width is not None:
        shader.uniform_float("lineWidth", line_width)
    batch.draw(shader)


def _draw_filled_rounded_rect(
    x: float, y: float, width: float, height: float, radius: float, color: tuple[float, ...]
) -> None:
    """Draw a filled rounded rect with its lower-left corner at (*x*, *y*)."""
    _draw_sdf_round_rect(x, y, width, height, radius, color, _get_sdf_fill_shader())


def _draw_rounded_rect_border(
    x: float, y: float, width: float, height: float, radius: float, color: tuple[float, ...], line_width: float = 1.0
) -> None:
    """Stroke a rounded rect border with its lower-left corner at (*x*, *y*)."""
    _draw_sdf_round_rect(x, y, width, height, radius, color, _get_sdf_border_shader(), line_width)


def _draw_sdf_round_rect_varying(
    x: float,
    y: float,
    width: float,
    height: float,
    radii: tuple[float, float, float, float],
    color: tuple[float, ...],
    shader: gpu.types.GPUShader,
    line_width: float | None = None,
) -> None:
    """Draw a per-corner rounded rect through *shader* at (*x*, *y*).

    *radii* orders the corners (TL, TR, BR, BL); each is clamped to half the
    rect's shorter side. *line_width* is passed to the shader as the stroke
    width when set.
    """
    if width <= 0 or height <= 0:
        return
    max_r = min(width / 2, height / 2)
    radii = tuple(max(0.0, min(radius, max_r)) for radius in radii)
    half_w, half_h = width / 2, height / 2
    batch = _get_cached_quad_batch(shader, width, height, pad=0.0)
    shader.bind()
    shader.uniform_float("ModelViewProjectionMatrix", _translated_mvp(x + half_w, y + half_h))
    shader.uniform_float("color", _srgb_to_linear(color))
    shader.uniform_float("halfSize", (half_w, half_h))
    shader.uniform_float("radii", radii)
    if line_width is not None:
        shader.uniform_float("lineWidth", line_width)
    batch.draw(shader)


def _draw_filled_rounded_rect_varying(
    x: float, y: float, width: float, height: float, radii: tuple[float, float, float, float], color: tuple[float, ...]
) -> None:
    """Draw a filled per-corner rounded rect with its lower-left corner at (*x*, *y*)."""
    _draw_sdf_round_rect_varying(x, y, width, height, radii, color, _get_varying_fill_shader())


def _draw_dashed_vline(
    x: float, y0: float, y1: float, color: tuple[float, ...], thickness: float, dash: float, gap: float
) -> None:
    """Draw a vertical dashed line at *x* from *y0* up to *y1*.

    The pattern starts at the bottom and the top segment shortens to fit,
    so the line ends exactly at *y1*.
    """
    if y1 <= y0 or thickness <= 0.0 or dash + gap <= 0.0:
        return
    span = y1 - y0
    step = dash + gap
    offset = 0.0
    while offset < span:
        segment = min(dash, span - offset)
        _draw_filled_rounded_rect(x, y0 + offset, thickness, segment, 0.0, color)
        offset += step


def _draw_tinted_image(x: float, y: float, draw_size: float, texture: Any, color: tuple[float, ...]) -> None:
    """Draw a ``draw_size`` square icon texture with its lower-left corner at ``(x, y)``.

    The source art is white with alpha; the texture alpha masks the
    uniform *color*.
    """
    if draw_size <= 0 or texture is None:
        return
    shader = _get_tinted_image_shader()
    key = round(float(draw_size), 3)
    batch = _TINTED_IMAGE_BATCH_CACHE.get(key)
    if batch is None:
        if len(_TINTED_IMAGE_BATCH_CACHE) >= 16:
            _TINTED_IMAGE_BATCH_CACHE.clear()
        half = key / 2.0
        batch = batch_for_shader(
            shader,
            "TRIS",
            {
                "pos": [(-half, -half, 0.0), (half, -half, 0.0), (half, half, 0.0), (-half, half, 0.0)],
                "uv": [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)],
            },
            indices=((0, 1, 2), (2, 3, 0)),
        )
        _TINTED_IMAGE_BATCH_CACHE[key] = batch
    shader.bind()
    shader.uniform_float("ModelViewProjectionMatrix", _translated_mvp(x + key / 2.0, y + key / 2.0))
    shader.uniform_float("color", _srgb_to_linear(color))
    shader.uniform_sampler("image", texture)
    batch.draw(shader)


def _begin_scissor(rect: tuple[float, float, float, float]) -> tuple[bool, tuple[int, ...]] | None:
    """Clip later draws to *rect*; return the previous test state for ``_end_scissor``.

    The rect is set before the test is enabled, because ``scissor_set``
    marks the framebuffer dirty on OpenGL and the later flush has to
    reach the driver. None means the test was left alone (degenerate
    rect, or a backend without scissor state).
    """
    x, y, width, height = rect
    if width <= 0 or height <= 0:
        return None
    was_active = False
    old_rect: tuple[int, ...] = (0, 0, 0, 0)
    try:
        was_active = bool(gpu.state.scissor_test_get())
        if was_active:
            old_rect = tuple(gpu.state.scissor_get())
    except (AttributeError, RuntimeError, TypeError):
        # An unreadable prior state still allows clipping; teardown then
        # turns the test off instead of restoring a rect.
        was_active, old_rect = False, (0, 0, 0, 0)
    try:
        gpu.state.scissor_set(int(round(x)), int(round(y)), int(round(width)), int(round(height)))
        gpu.state.scissor_test_set(True)
    except (AttributeError, RuntimeError, TypeError):
        # Half-applied: put the test state back so a failed begin never
        # leaves clipping armed (or disarmed) behind the caller's back.
        try:
            gpu.state.scissor_test_set(was_active)
        except (AttributeError, RuntimeError, TypeError):
            pass
        return None
    return was_active, old_rect


def _end_scissor(saved: tuple[bool, tuple[int, ...]] | None) -> None:
    """Restore the scissor test state captured by ``_begin_scissor``."""
    if saved is None:
        return
    was_active, old_rect = saved
    try:
        if was_active:
            gpu.state.scissor_set(*old_rect)
            gpu.state.scissor_test_set(True)
        else:
            gpu.state.scissor_test_set(False)
    except (AttributeError, RuntimeError, TypeError):
        pass


# Cap heights measured once per (font, size): the probe text never
# changes between calls, but the overlay draws many labels per frame.
_CAP_HEIGHT_CACHE: dict[tuple[int, int], float] = {}


def _draw_centered_text(
    font_id: int,
    text: str,
    center_x: float,
    center_y: float,
    color: tuple[float, ...],
    size: int,
    shadow_type: int = 0,
    shadow_color: tuple[float, ...] = (0.0, 0.0, 0.0, 0.5),
    shadow_offset: tuple[int, int] = (0, 0),
) -> None:
    """Draw *text* centered on (*center_x*, *center_y*) in screen space.

    A nonzero *shadow_type* enables the blf shadow (theme UI shadow, or
    the outline level with zero offset) for the draw.
    """
    if len(color) == 3:
        color = color + (1.0,)
    blf.size(font_id, size)
    # Center the cap box: blf.dimensions measures the glyph box from the
    # baseline, and a caps-only probe keeps the box above it, so the
    # baseline offset follows the glyph mass.
    cap_key = (font_id, size)
    cap_h = _CAP_HEIGHT_CACHE.get(cap_key)
    if cap_h is None:
        cap_h = blf.dimensions(font_id, "A")[1]
        _CAP_HEIGHT_CACHE[cap_key] = cap_h
    text_w, _text_h = blf.dimensions(font_id, text)
    # Floor, never round: rounding the absolute position flips parity as
    # the panel moves one pixel, stepping the text relative to its
    # button while the box fill stays put.
    blf.position(font_id, floor(center_x - text_w / 2.0), floor(center_y - cap_h / 2.0), 0)
    blf.color(font_id, *color)
    if shadow_type:
        blf.enable(font_id, blf.SHADOW)
        blf.shadow(font_id, shadow_type, *shadow_color)
        blf.shadow_offset(font_id, shadow_offset[0], shadow_offset[1])
    # blf draws in screen space and restores blending to NONE afterwards.
    gpu.state.blend_set("ALPHA")
    try:
        blf.draw(font_id, text)
    finally:
        if shadow_type:
            blf.disable(font_id, blf.SHADOW)
        gpu.state.blend_set("ALPHA")


def _clear_gpu_caches() -> None:
    """Drop cached shaders and quad batches (called on unregister)."""
    global _BORDER_SDF_SHADER, _FILL_SDF_SHADER, _TINTED_IMAGE_SHADER
    global _HORIZONTAL_FADE_SHADER, _HORIZONTAL_FADE_BATCH
    _BATCH_CACHE.clear()
    _TINTED_IMAGE_BATCH_CACHE.clear()
    _CAP_HEIGHT_CACHE.clear()
    _srgb_to_linear_cached.cache_clear()
    _HORIZONTAL_FADE_BATCH = None
    _FILL_SDF_SHADER = None
    _BORDER_SDF_SHADER = None
    _TINTED_IMAGE_SHADER = None
    _HORIZONTAL_FADE_SHADER = None
