#ifndef SandyHeld_h
#define SandyHeld_h

// What she holds: the shape of each thing and its colours. The numbers are the table's `props`.

#include "SandyShapes.h"

enum SandyProp { noProp, heartProp, pillowProp, bookProp, laptopProp, blanketProp, lanternProp, glassProp, pageProp };

inline bool holds(constant SandyUniforms &u, SandyProp prop) { return int(u.prop.x) == prop && u.prop.y > 0.01; }

/// A point of her space from the middle of what she holds.
inline float3 fromProp(constant SandyUniforms &u, float3 q) {
    q -= u.propAt.xyz;
    q.xy = turned(q.xy, u.propAt.w);
    return q;
}

inline float3 leaning(float3 p, float by) {
    p.yz = turned(p.yz, by);
    return p;
}

/// The open book's two halves rise to the sides.
inline float3 openBook(float3 p) {
    p = leaning(p, 0.62);
    p.y -= abs(p.x) * 0.25;
    return p;
}

/// Half as high as each thing is: it lights up from the bottom to the top.
inline float halfHeight(SandyProp prop) {
    switch (prop) {
        case heartProp: return 0.13;
        case bookProp: return 0.10;
        case lanternProp: case pageProp: return 0.15;
        case glassProp: return 0.17;
        default: return 0.16;
    }
}

/// How high the blanket reaches at `x`, up to her nose.
inline float blanketEdge(constant SandyUniforms &u, float x) {
    return mix(-0.03, 0.405, u.prop.y) + 0.010 * sin(x * 19 + 1) * u.prop.y;
}

inline float blanket(constant SandyUniforms &u, float3 q, float3 inHead) {
    float3 from = float3(u.base.x, 0.030, u.base.z), a = q - from, b = float3(u.neck.x, 0.40, u.neck.z) - from;
    float g = saturate(dot(a, b) / dot(b, b));
    float d = length(a - b * g) - mix(0.250, 0.180, g) - 0.008 * sin(atan2(a.x, a.z) * 9 + q.y * 7) * (1 - g);
    d = max(melt(d, ellipsoid(inHead, u.headSize.xyz + 0.016), 0.05), 0.004 - q.y);
    return max(d * 0.9, q.y - blanketEdge(u, q.x));
}

inline float pillow(float3 p) {
    float2 k = p.xy / float2(0.215, 0.125), pinch = 1 + 0.16 * (min(k.yx * k.yx, 1.2) - 0.6);
    float2 e = abs(p.xy / pinch) - float2(0.200, 0.112);
    float flat = length(max(e, 0.0)) + min(max(e.x, e.y), 0.0) - 0.012, c = saturate(-flat / 0.075);
    float thick = 0.070 * sqrt(c * (2 - c));
    return (length(float2(max(flat + 0.012, 0.0), max(abs(p.z) - thick, 0.0))) - 0.012) * 0.62;
}

inline float lantern(float3 p) {
    float r = length(p.xz);
    float d = max(r - mix(0.050, 0.036, ramp(-0.06, 0.06, p.y)), abs(p.y) - 0.060) - 0.004;
    d = min(d, max(r - mix(0.052, 0.004, saturate((p.y - 0.060) / 0.050)), abs(p.y - 0.085) - 0.026) - 0.003);
    d = min(d, max(r - 0.056, abs(p.y + 0.068) - 0.008) - 0.003);
    d = min(d, length(float2(length(p.xy - float2(0, 0.126)) - 0.017, p.z)) - 0.0045);
    return d * 0.8;
}

inline float magnifier(float3 p) {
    float r = length(p.xy);
    const float2 handle = float2(0.45, -0.89);
    float d = length(float2(r - 0.064, p.z)) - 0.0105;
    d = min(d, box(p, float3(0.060, 0.060, 0.002), 0.001) + max(r - 0.062, 0.0));
    return min(d, length(float3(p.xy - handle * clamp(dot(p.xy, handle), 0.072, 0.150), p.z)) - 0.0135);
}

inline float laptop(float3 p) {
    float3 lid = p - float3(0, -0.055, 0), keys = lid + float3(0, 0, 0.080);
    lid = leaning(lid, -0.22);
    return min(box(lid - float3(0, 0.100, 0), float3(0.158, 0.098, 0.0065), 0.0055),
               box(keys, float3(0.158, 0.006, 0.080), 0.005));
}

/// The distance to what she holds, as much of it as there is. `inHead` is the same point from her head.
inline float held(constant SandyUniforms &u, float3 q, float3 inHead) {
    SandyProp prop = SandyProp(int(u.prop.x));
    if (prop == blanketProp) return blanket(u, q, inHead);
    float3 p = fromProp(u, q) / u.prop.z;
    float d;
    switch (prop) {
        case heartProp: d = length(float2(max(heartAt(p.xy, 0.235) + 0.050, 0.0), p.z)) - 0.050; break;
        case pillowProp: d = pillow(p); break;
        case bookProp: d = box(openBook(p), float3(0.135, 0.009, 0.088), 0.005) * 0.8; break;
        case lanternProp: d = lantern(p); break;
        case glassProp: d = magnifier(p); break;
        case pageProp: d = box(leaning(p, -0.16), float3(0.098, 0.128, 0.005), 0.004); break;
        default: d = laptop(p);
    }
    float h = halfHeight(prop);
    return max(d, p.y - mix(-h - 0.01, h + 0.02, u.prop.y)) * u.prop.z;
}

// ─── Their colours: p is from the thing's middle, `rim` is how much it is seen from its side ───

inline float3 blanketColour(constant SandyUniforms &u, float3 q, float3 n, float rim) {
    float2 g = float2(atan2(q.x, q.z + 0.05) * 0.30, q.y);
    float3 c = mix(float3(0.07, 0.05, 0.34), float3(0.27, 0.22, 0.74), 0.5 + 0.5 * dot(n, float3(-0.3, 0.75, 0.6)));
    float stripe = abs(wrap(g.y + 0.012 * sin(g.x * 22), 0.085) - 0.042);
    c = mix(c, float3(0.42, 0.38, 0.92), 0.50 * ramp(0.012, 0.006, stripe));
    float2 cell = float2(wrap(g.x + step(0.10, wrap(g.y, 0.20)) * 0.07, 0.14) - 0.07, wrap(g.y, 0.10) - 0.05);
    c = mix(c, float3(1, 0.93, 0.72), ramp(0.002, -0.002, star(cell, 0.021)));
    c = mix(c, float3(0.80, 0.94, 1), ramp(-0.022, -0.016, q.y - blanketEdge(u, q.x)));
    return (c + float3(0.25, 0.30, 0.45) * rim) * mix(1.0, u.headSize.w, 0.8);
}

inline float3 bookColour(float3 p) {
    p = leaning(p, 0.62);
    float edge = min(0.135 - abs(p.x), 0.088 - abs(p.z));
    float heart = heartAt(float2(abs(p.x) - 0.066, -p.z), 0.045);
    float line = max(max(ramp(0.013, 0.007, edge), ramp(0.0065, 0.003, abs(p.x))), 0.9 * ramp(0.004, -0.002, heart));
    float3 cover = float3(0.05, 0.20, 0.62) + float3(0.10, 0.22, 0.22) * ramp(-0.09, 0.09, -p.z);
    return mix(cover, float3(0.80, 0.97, 1), line);
}

inline float3 pageColour(float3 p) {
    p = leaning(p, -0.16);
    float l = segment(p.xy, float2(-0.066, 0.078), float2(0.020, 0.078)) - 0.004;
    for (int i = 0; i < 4; i++) {
        float y = 0.022 - 0.034 * i;
        l = min(l, segment(p.xy, float2(-0.066, y), float2(i == 3 ? 0.010 : 0.066 - 0.022 * (i % 2), y)));
    }
    return mix(mix(float3(0.62, 0.88, 1), float3(0.95, 1, 1), ramp(-0.13, 0.13, p.y)),
               float3(0.06, 0.32, 0.86), ramp(0.0082, 0.0052, l));
}

inline float3 magnifierColour(float3 p, float rim) {
    float r = length(p.xy);
    if (r > 0.080) return mix(float3(0.45, 0.40, 1), float3(0.75, 0.72, 1), rim);
    if (r >= 0.056) return float3(0.86, 0.97, 1);
    float shine = ramp(0.030, 0.0, abs(p.x - p.y * 0.7 + 0.020));
    return mix(float3(0.10, 0.36, 0.88), float3(0.55, 0.86, 1), shine) * 0.9 + 0.05;
}

inline float3 lanternColour(float3 p, float3 n, float rim, float t) {
    float panes = step(abs(p.y), 0.054) * step(length(p.xz), 0.0535);
    float pane = panes * ramp(0.16, 0.24, abs(fract(atan2(p.x, p.z) * 0.9549 + 0.5) - 0.5) * 2)
        * ramp(0.054, 0.046, abs(p.y));
    float flame = exp(-p.y * p.y * 900) * (0.85 + 0.15 * sin(t * 7));
    float3 c = mix(float3(0.80, 0.50, 0.14), float3(1, 0.84, 0.42), 0.5 + 0.5 * dot(n, float3(-0.4, 0.6, 0.6)));
    return mix(c, mix(float3(1, 0.62, 0.20), float3(1, 0.96, 0.78), flame), pane) + float3(0.25, 0.18, 0.06) * rim;
}

inline float3 laptopColour(float3 p, float rim) {
    float2 g = leaning(p - float3(0, -0.055, 0), -0.22).xy - float2(0, 0.100);
    float2 e = abs(g) - float2(0.158, 0.098);
    const float3 light = float3(0.86, 0.98, 1);
    float3 c = mix(float3(0.10, 0.13, 0.55), float3(0.30, 0.24, 0.88), ramp(-0.12, 0.16, g.y + g.x * 0.5));
    c = mix(c, float3(0.62, 0.86, 1), ramp(0.011, 0.005, -max(e.x, e.y)) * 0.95 + rim * 0.3);
    c = mix(c, light, ramp(0.004, -0.002, abs(length(g) - 0.036) - 0.0038));
    return mix(c, light, ramp(0.004, -0.002, heartAt(g, 0.034)));
}

inline float3 heartColour(float3 p, float rim, float t) {
    return PINK * (0.80 + 0.16 * ramp(-0.1, 0.12, p.y))
        + float3(0, 0.16, 0.12) * ramp(0.12, -0.05, length(p.xy - float2(-0.045, 0.045)))
        + float3(0.35, 0.55, 0.25) * rim + float3(0, 0.06, 0.04) * sin(t * 2.6);
}

inline float3 heldColour(constant SandyUniforms &u, float3 q, float3 n, float facing) {
    SandyProp prop = SandyProp(int(u.prop.x));
    float rim = pow(1 - facing, 2.2), t = u.stand.w;
    if (prop == blanketProp) return blanketColour(u, q, n, rim);
    float3 p = fromProp(u, q) / u.prop.z, c;
    switch (prop) {
        case heartProp: c = heartColour(p, rim, t); break;
        case pillowProp:
            c = (mix(float3(0.20, 0.42, 0.86), float3(0.42, 0.66, 0.98), ramp(-0.12, 0.12, p.y))
                 + float3(0.35, 0.32, 0.10) * rim) * u.headSize.w;
            break;
        case bookProp: c = bookColour(p); break;
        case lanternProp: c = lanternColour(p, n, rim, t); break;
        case glassProp: c = magnifierColour(p, rim); break;
        case pageProp: c = pageColour(p); break;
        default: c = laptopColour(p, rim);
    }
    // The edge it lights up along.
    float h = halfHeight(prop), edge = mix(-h - 0.01, h + 0.02, u.prop.y) - p.y;
    return mix(c, float3(0.90, 0.99, 1), step(u.prop.y, 0.995) * ramp(0.020, 0.004, edge));
}

#endif
