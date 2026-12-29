#ifndef SandyShapes_h
#define SandyShapes_h

// What the shader is told each frame (SandyPainter.swift writes the same rows), and the shapes and
// small sums the parts of the drawing share. Distances are negative inside a shape.

#include <metal_stdlib>
using namespace metal;

struct SandyUniforms {
    float4 view;           // the picture's middle and height in the room's view; pixels across
    float4 stand;          // where she stands in the room; the time in seconds
    float4 base;           // the bottom of her body; how wide she is
    float4 neck;           // the top of her body; how far she is turned
    float4 head;           // the middle of her head; how far she is rolled over
    float4 headSize;       // its half width, height and depth; how bright she is
    float4 look;           // her head turned right, down, on its side; the warm light in her chest
    float4 leftShoulder;   // w: how far the arm is folded in front of her
    float4 leftElbow;      // w: how much the elbow rests in her side
    float4 leftHand;
    float4 rightShoulder;
    float4 rightElbow;
    float4 rightHand;
    float4 leftEye;        // open, a line, squeezed from the side, size
    float4 rightEye;
    float4 eyeShape;       // the line's bend, a pointed roof, round; her mouth
    float4 lidGaze;        // the lid down and slanted; the gaze to a side and crossed
    float4 cheek;          // blush, sunglasses, a tear; what is behind her: 1 her home, 0 a dark screen, -1 a light one
    float4 prop;           // which, how much of it, its size
    float4 propAt;         // where, and how it turns
    float4 sign;           // which, how much of it, how far it has fallen
    float4 signAt;         // where a moving one is, and how far along
    float4 hatDoor;        // which hat, how much of it; the door's light; the rings in colours
    float4 shelf;          // the light on the shelf: where, how much
    float4 top;            // the middle of her head in the picture, and one of her units there
    float4 wall;           // the same for what she draws on the wall
    float4 ink;            // how much of the line there is, how bright, its number of points
    float4 voice;          // how loud, whether she is at a word
};

// ─── Her in the room ───
constant float SIZE = 0.90;            // one of her units in the room
constant float FLOOR = -0.55;
constant float3 DEEP(0.0, 0.185, 0.57), MID(0.06, 0.47, 0.98), EDGE(0.33, 0.78, 1.0);
constant float3 LINE(0.86, 0.98, 1.0), GLOW(0.03, 0.36, 1.0), PINK(1.0, 0.42, 0.88);

// ─── Small sums ───

/// 0 at `a`, 1 at `b`, soft at both ends. `a` may be the larger one.
inline float ramp(float a, float b, float x) {
    float k = saturate((x - a) / (b - a));
    return k * k * (3 - 2 * k);
}

inline float2 turned(float2 v, float a) {
    float c = cos(a), s = sin(a);
    return float2(c * v.x + s * v.y, c * v.y - s * v.x);
}

inline float wrap(float x, float by) { return x - by * floor(x / by); }
inline float2 way(float a) { return float2(cos(a), sin(a)); }

/// The nearer of two shapes, melted together over `k`.
inline float melt(float a, float b, float k) {
    float h = max(k - abs(a - b), 0.0) / k;
    return min(a, b) - h * h * k * 0.25;
}

// ─── Shapes ───

inline float ellipsoid(float3 p, float3 r) {
    float k = length(p / r), l = length(p / (r * r));
    return k < 0.001 ? -min(r.x, min(r.y, r.z)) : k * (k - 1) / l;
}

inline float box(float3 p, float3 size, float round) {
    float3 a = abs(p) - size + round;
    return length(max(a, 0.0)) + min(max(a.x, max(a.y, a.z)), 0.0) - round;
}

inline float segment(float2 p, float2 a, float2 b) {
    float2 q = p - a, c = b - a;
    return length(q - c * saturate(dot(q, c) / dot(c, c)));
}

/// A heart one unit high, its point at the origin.
inline float heart(float2 p) {
    p.x = abs(p.x);
    if (p.y + p.x > 1) return length(p - float2(0.25, 0.75)) - 0.35355;
    float2 a = p - float2(0, 1), b = p - 0.5 * max(p.x + p.y, 0.0);
    return sqrt(min(dot(a, a), dot(b, b))) * sign(p.x - p.y);
}

/// A heart `s` high around its middle.
inline float heartAt(float2 p, float s) { return heart(p / s + float2(0, 0.55)) * s; }

inline float star(float2 p, float r) {
    const float2 a = float2(0.809017, -0.587785), b = float2(-0.809017, -0.587785);
    p.x = abs(p.x);
    p -= 2 * max(dot(a, p), 0.0) * a;
    p -= 2 * max(dot(b, p), 0.0) * b;
    p.x = abs(p.x);
    p.y -= r;
    float2 e = 0.45 * float2(0.587785, 0.809017) - float2(0, 1);
    float h = clamp(dot(p, e) / dot(e, e), 0.0, r);
    return length(p - e * h) * sign(p.y * e.x - p.x * e.y);
}

/// The distance to a bent line, and how far along it that is: 0 at `a`, 1 at `c`.
inline float2 bent(float3 p, float3 a, float3 b, float3 c) {
    float3 u = b - a, v = a - 2 * b + c, w = u * 2, d = a - p;
    float kk = 1 / dot(v, v), kx = kk * dot(u, v), ky = kk * (2 * dot(u, u) + dot(d, v)) / 3, kz = kk * dot(d, u);
    float q = ky - kx * kx, r = kx * (2 * kx * kx - 3 * ky) + kz, h = r * r + 4 * q * q * q;
    if (h >= 0) {
        h = sqrt(h);
        float2 x = (float2(h, -h) - r) / 2, y = sign(x) * pow(abs(x), float2(1.0 / 3.0));
        float s = saturate(y.x + y.y - kx);
        return float2(length(d + (w + v * s) * s), s);
    }
    float z = sqrt(-q), o = acos(clamp(r / (q * z * 2), -1.0, 1.0)) / 3, m = cos(o), n = sin(o) * 1.7320508;
    float2 s = saturate(float2(m + m, -n - m) * z - kx);
    float e = length(d + (w + v * s.x) * s.x), f = length(d + (w + v * s.y) * s.y);
    return e < f ? float2(e, s.x) : float2(f, s.y);
}

/// Lays colour `k` over the picture `c` inside the shape at distance `d`, with a little light round it.
inline void lay(thread float4 &c, float d, float3 k, float amount, float pixel) {
    float f = amount * ramp(pixel, -pixel, d);
    c = float4(c.rgb * (1 - f) + k * f, c.a * (1 - f) + f);
    c.rgb += k * 0.30 * amount * exp(-max(d, 0.0) * 42) * (1 - f);
}

#endif
