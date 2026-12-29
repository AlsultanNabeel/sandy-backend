#ifndef SandyBody_h
#define SandyBody_h

// Her body: one soft shape of glass with two arms that grow out of it, her face, and her colours.

#include "SandyHeld.h"

/// Where her mouth would be. None is drawn there: only the light of her voice comes from it.
constant float2 LIPS(0.0, -0.100);

/// Her voice's last second, thirty-two levels; `ago` in seconds.
inline float said(constant float *levels, float ago) {
    float x = clamp(ago * 30, 0.0, 30.99);
    int i = int(x);
    return mix(levels[i], levels[i + 1], fract(x));
}

/// A point of the room in her own space.
inline float3 toHer(constant SandyUniforms &u, float3 p) {
    p = (p - u.stand.xyz) / SIZE;
    p.xz = turned(p.xz, -u.neck.w);
    p.y -= 0.38;
    p.xy = turned(p.xy, u.head.w);
    p.y += 0.38;
    return p;
}

inline float3 toHead(constant SandyUniforms &u, float3 p) {
    p -= u.head.xyz;
    p.xz = turned(p.xz, -u.look.x);
    p.yz = turned(p.yz, u.look.y);
    p.xy = turned(p.xy, u.look.z);
    return p;
}

inline float torso(constant SandyUniforms &u, float3 q, float3 inHead) {
    float3 a = q - u.base.xyz, b = u.neck.xyz - u.base.xyz;
    float h = saturate(dot(a, b) / dot(b, b));
    float d = length(a - b * h) - mix(0.158, 0.074, ramp(0, 1.05, h)) * u.base.w;
    return melt(d, ellipsoid(inHead, u.headSize.xyz), 0.060);
}

struct Arm {
    float3 shoulder, elbow, hand;
    float folded, tucked;
};

inline Arm leftArm(constant SandyUniforms &u) {
    return { u.leftShoulder.xyz, u.leftElbow.xyz, u.leftHand.xyz, u.leftShoulder.w, u.leftElbow.w };
}

inline Arm rightArm(constant SandyUniforms &u) {
    return { u.rightShoulder.xyz, u.rightElbow.xyz, u.rightHand.xyz, u.rightShoulder.w, u.rightElbow.w };
}

/// One arm, a single tube from shoulder to hand; y is how softly it joins her. It grows out of her at
/// the shoulder and is a shape of its own further along. Folded in front of her it stays one piece
/// with her all along the upper arm.
inline float2 armShape(float3 q, Arm arm) {
    float2 e = bent(q, arm.shoulder, arm.elbow, arm.hand);
    float soft = mix(0.060, 0.004, ramp(0.02, 0.42, e.y));
    if (arm.folded > 0.01) {
        float3 m = mix(mix(arm.shoulder, arm.elbow, 0.46), mix(arm.elbow, arm.hand, 0.46), 0.46);
        float3 g = q - arm.shoulder, h = m - arm.shoulder;
        float upper = length(g - h * saturate(dot(g, h) / dot(h, h)));
        soft = mix(soft, mix(0.085, 0.004, ramp(0.055, 0.135, upper)), arm.folded);
        soft = mix(soft, mix(0.062, 0.012, ramp(0.55, 0.95, e.y)), arm.tucked);
    }
    float d = e.x - mix(0.040, 0.058, ramp(0.1, 0.95, e.y));
    if (arm.tucked > 0.01) {   // the hand at her chin has a thumb
        float3 thumb = q - arm.hand - float3(sign(arm.shoulder.x) * 0.046, -0.026, 0.012);
        d = melt(d, length(thumb) - 0.030 * min(arm.tucked, 1.0), 0.022);
    }
    return float2(d, soft);
}

/// Where a folded arm lies over its own upper arm there is no outline, so shoulder, elbow and hand
/// read as one arm.
inline float overItself(float2 q, Arm arm) {
    float3 m = mix(mix(arm.shoulder, arm.elbow, 0.52), mix(arm.elbow, arm.hand, 0.52), 0.52);
    return arm.folded * ramp(0.062, 0.030, segment(q, mix(arm.shoulder.xy, m.xy, 0.10), m.xy));
}

/// The distance to her or to what she holds; y is 1 on what she holds.
inline float2 scene(constant SandyUniforms &u, float3 p) {
    float3 q = toHer(u, p), inHead = toHead(u, q);
    float2 a = armShape(q, leftArm(u)), b = armShape(q, rightArm(u));
    float d = melt(melt(torso(u, q, inHead), a.x, a.y), b.x, b.y);
    float what = 0;
    if (u.prop.y > 0.01) {
        float h = held(u, q, inHead);
        if (h < d) { d = h; what = 1; }
    }
    return float2(d * SIZE * 0.86, what);
}

inline float3 normalAt(constant SandyUniforms &u, float3 p) {
    const float2 e = float2(0.0009, -0.0009);
    return normalize(e.xyy * scene(u, p + e.xyy).x + e.yyx * scene(u, p + e.yyx).x
                     + e.yxy * scene(u, p + e.yxy).x + e.xxx * scene(u, p + e.xxx).x);
}

// ─── Her face. p is on her head, from its middle ───

/// One eye, 0 on its edge: an upright pill, a line that smiles, sleeps or laughs, or squeezed shut
/// from the side. A lid can come down over it.
inline float eyeShape(constant SandyUniforms &u, float2 p, float side, float4 eye) {
    p.x *= side;   // x grows outwards
    p /= eye.w;
    float bend = u.eyeShape.x, pointed = u.eyeShape.y, round = u.eyeShape.z;
    float tall = 0.036 * eye.x * (1 - 0.25 * round);
    float pill = segment(p, float2(0, tall), float2(0, -tall - 0.0001)) - mix(0.0225, 0.0345, round);
    float lid = u.lidGaze.x;
    pill = max(pill, p.y - mix(0.075, 0.004, lid) + u.lidGaze.y * (p.x + 0.006) * step(0.01, lid));
    float line = 9;
    float2 from = float2(-0.047, 0);
    for (int i = 1; i <= 10; i++) {
        float x = -1 + 0.2 * i;
        float2 to = float2(x * 0.047, bend * (1 - mix(x * x, abs(x), pointed)));
        line = min(line, segment(p + float2(0, bend * 0.45), from, to));
        from = to;
    }
    line -= 0.0118;
    float squeezed = min(segment(p, float2(-0.034, 0), float2(0.036, 0.036)),
                         segment(p, float2(-0.034, 0), float2(0.036, -0.036))) - 0.0125;
    float k = ramp(0.25, 0.75, eye.y), m = ramp(0.25, 0.75, eye.z);
    float d = mix(mix(pill, line, k), squeezed, m);
    return (d + 0.020 * (1 - abs(2 * k - 1)) + 0.020 * (1 - abs(2 * m - 1))) * eye.w;
}

inline float3 blush(float3 c, float2 p, float much) {
    float2 m = float2(abs(p.x) - 0.168, p.y + 0.052);
    float marks = min(min(segment(m, float2(-0.022, -0.010), float2(-0.014, 0.012)),
                          segment(m, float2(-0.003, -0.010), float2(0.005, 0.012))),
                      segment(m, float2(0.016, -0.010), float2(0.024, 0.012)));
    c = mix(c, float3(1, 0.40, 0.74), much * 0.85 * ramp(1, 0.1, length(m / float2(0.055, 0.034))));
    return mix(c, float3(1, 0.72, 0.90), much * ramp(0.0035, 0, marks) * 0.9);
}

/// Her sunglasses come down over her eyes.
inline float3 sunglasses(float3 c, float2 p, float side, float down) {
    float2 g = p - float2(0, 0.010 + 0.20 * (1 - down)), m = float2(abs(g.x) - 0.092, g.y + 0.004);
    float2 e = abs(m) - float2(0.082 - 0.16 * max(-m.y, 0.0), 0.060) + 0.034, wide = float2(abs(g.x), g.y);
    float d = length(max(e, 0.0)) + min(max(e.x, e.y), 0.0) - 0.034;
    d = min(d, segment(wide, float2(0, 0.026), float2(0.03, 0.026)) - 0.008);
    d = min(d, segment(wide, float2(0.15, 0.034), float2(0.30, 0.044)) - 0.008);
    float3 k = mix(float3(0.004, 0.010, 0.045), float3(0.05, 0.16, 0.42), ramp(-0.04, 0.06, m.y));
    k += float3(0.45, 0.70, 0.85) * ramp(0.010, 0, abs(m.x * side * 0.8 + m.y - 0.012)) * step(abs(m.y), 0.044) * 0.55;
    k = mix(k, float3(0.35, 0.78, 1), ramp(0.0065, 0.0025, abs(d + 0.003)));
    return mix(c, k, ramp(0, 0.35, down) * ramp(0.0022, -0.0022, d));
}

/// The light her voice comes from: it swells and brightens with every word, and sinks to an ember
/// between them.
inline float3 voiceLight(constant SandyUniforms &u, constant float *levels, float3 c, float2 p) {
    float loud = u.voice.x, much = saturate(0.34 + 0.75 * loud + 0.45 * levels[0]);
    float v = u.voice.y * mix(0.34, much, ramp(0.02, 0.12, loud)), r = length((p - LIPS) / float2(1.35, 1));
    c = mix(c, float3(0.10, 0.62, 1), v * 0.90 * exp(-r * r / 0.0100));
    c = mix(c, float3(0.45, 0.92, 1), saturate(v * 1.3) * exp(-r * r / (0.0011 + 0.0022 * v)));
    return mix(c, float3(0.96, 1, 1), saturate(v * 1.5) * ramp(1, 0.25, r / (0.016 + 0.030 * v)));
}

inline float3 eyes(constant SandyUniforms &u, float3 c, float2 p) {
    p.y -= 0.012;
    float side = p.x < 0 ? -1 : 1;
    float2 middle = float2(side * (0.092 - 0.032 * u.lidGaze.w) + 0.034 * u.lidGaze.z, 0);
    float d = eyeShape(u, p - middle, side, side < 0 ? u.leftEye : u.rightEye);
    d += 0.2 * ramp(0.6, 0.95, u.cheek.y);   // gone behind the sunglasses
    c = mix(c, c * 0.55 + GLOW * 0.10, 0.6 * ramp(0.06, 0, d));
    c += float3(0.16, 0.50, 0.60) * exp(-max(d, 0.0) * 48) * 0.42;
    return mix(c, float3(0.95, 0.995, 1), ramp(0.0022, -0.0022, d));
}

inline float3 openMouth(float3 c, float2 p, float open) {
    float k = length((p - float2(0, -0.092)) / float2(0.030, 0.036 * open + 0.004)) - 1;
    c = mix(c, float3(0.005, 0.05, 0.19), ramp(0.06, -0.06, k));
    return c + float3(0.25, 0.55, 0.60) * ramp(0.22, 0, abs(k)) * open * 0.7;
}

inline float3 tear(float3 c, float2 p, float much, float t) {
    float f = fract(t * 0.22);
    float2 m = p - float2(-0.112, mix(-0.035, -0.118, f));
    float k = length(m * float2(1, m.y > 0 ? 0.55 : 1)) - 0.0125;
    return mix(c, float3(0.72, 0.95, 1), much * ramp(0, 0.12, f) * ramp(1, 0.8, f) * ramp(0.003, -0.002, k));
}

inline float3 face(constant SandyUniforms &u, constant float *levels, float3 c, float2 p) {
    c = voiceLight(u, levels, c, p);
    if (u.cheek.x > 0.02) c = blush(c, p, u.cheek.x);
    c = eyes(u, c, p);
    if (u.eyeShape.w > 0.02) c = openMouth(c, p, u.eyeShape.w);
    if (u.cheek.z > 0.02) c = tear(c, p, u.cheek.z, u.stand.w);
    if (u.cheek.y > 0.02) c = sunglasses(c, p, p.x < 0 ? -1 : 1, u.cheek.y);
    return c;
}

// ─── Her colours ───

/// The light on her from what she holds, and from the warmth in her chest.
inline float3 litByProp(constant SandyUniforms &u, float3 c, float3 q, float onHead) {
    float3 h = q - u.propAt.xyz;
    float t = u.stand.w;
    if (holds(u, heartProp)) {
        c = mix(c, PINK, 0.50 * u.prop.y * exp(-dot(h, h) * mix(60.0, 16.0, u.prop.z)) * (1 - onHead * 0.35));
    } else if (holds(u, laptopProp)) {
        h -= float3(0, 0.12, -0.12);
        c += float3(0.10, 0.28, 0.30) * u.prop.y * exp(-dot(h, h) * 22) * (0.7 + 0.3 * sin(t * 3) * sin(t * 1.3));
    } else if (holds(u, lanternProp)) {
        c += float3(0.60, 0.32, 0.02) * u.prop.y * exp(-dot(h, h) * 26) * (0.92 + 0.08 * sin(t * 7));
    }
    return c;
}

inline float3 warmChest(constant SandyUniforms &u, float3 c, float2 q, float onHead) {
    float2 g = q - float2((u.leftHand.x + u.rightHand.x) * 0.5, u.leftHand.y + 0.020);
    float k = u.look.w * (1 - 0.7 * onHead) * (0.90 + 0.10 * sin(u.stand.w * 2.2)), r = dot(g, g);
    c += float3(0.62, 0.30, 0.02) * exp(-r * 26) * 0.55 * k;
    c = mix(c, float3(1, 0.80, 0.46), k * 0.85 * exp(-r * 130));
    return mix(c, float3(1, 0.97, 0.86), k * exp(-r * 620));
}

/// How much of an arm's own outline goes: over itself, and where a tucked elbow lies on her.
inline float noOutline(constant SandyUniforms &u, float3 q, float onHead, Arm a, Arm b) {
    float over = (1 - onHead) * max(overItself(q.xy, a), overItself(q.xy, b));
    float2 A = bent(q, a.shoulder, a.elbow, a.hand), B = bent(q, b.shoulder, b.elbow, b.hand);
    float3 flat = float3(q.xy, 0);
    float inside = ramp(0.010, -0.030, torso(u, flat, toHead(u, flat)));
    float tucked = max(a.tucked * ramp(0.085, 0.060, A.x) * ramp(0.90, 0.62, A.y),
                       b.tucked * ramp(0.085, 0.060, B.x) * ramp(0.90, 0.62, B.y));
    return max(over * mix(1.0, inside, max(a.tucked, b.tucked)), inside * (1 - onHead) * tucked);
}

/// Dark glass in the middle, blue towards the edge, a bright line along it.
inline float3 glass(float facing, float3 n, float onHead, float onArm, float low) {
    float rim = 1 - facing;
    float3 c = mix(DEEP, MID, ramp(0.05, 0.62, rim) * 0.80 + 0.06);
    c = mix(c, MID * float3(1, 1.02, 1), (1 - onHead) * (0.38 + 0.25 * low));
    c = mix(c, EDGE, low * low * 0.55 * (1 - onHead));
    // The wall of the glass: a second, softer outline inside.
    c += float3(0.03, 0.15, 0.10) * ramp(0.52, 0.44, facing) * (0.45 + 0.55 * onHead);
    c += float3(0.12, 0.26, 0.18) * ramp(0.040, 0, abs(facing - 0.505)) * onHead * 0.60
        * ramp(-0.7, 0.5, n.y + n.x * 0.6);
    // Arms are lighter, so they read in front of her.
    c = mix(c, EDGE * float3(0.75, 0.95, 1), onArm * (ramp(0.12, 0.70, rim) * 0.60 + 0.14));
    c = mix(c, EDGE, ramp(0.40, 0.80, rim) * (0.62 + 0.12 * onHead));
    return mix(c, LINE, ramp(0.70 - 0.16 * onArm, 0.88 - 0.10 * onArm, rim) * 0.95);
}

/// The colour of the point `p` that a look along `d` meets.
inline float3 skin(constant SandyUniforms &u, constant float *levels, float3 p, float3 d, bool onProp) {
    float3 q = toHer(u, p), n = normalAt(u, p);
    float facing = max(dot(n, -d), 0.0);
    if (onProp) return min(heldColour(u, q, n, facing), 1.0);
    float3 inHead = toHead(u, q);
    float onHead = ramp(0.012, 0, ellipsoid(inHead, u.headSize.xyz) - 0.004);
    Arm a = leftArm(u), b = rightArm(u);
    facing = mix(facing, max(facing, 0.72), noOutline(u, q, onHead, a, b));
    float onArm = ramp(0.014, 0.002, min(armShape(q, a).x, armShape(q, b).x))
        * ramp(0.02, 0.12, min(length(q - a.shoulder), length(q - b.shoulder)));
    float3 c = glass(facing, n, onHead, onArm, ramp(0.36, 0, q.y));
    float3 shine = normalize(float3(-0.45, 0.75, 0.62) - d);
    c += float3(0.30, 0.38, 0.32) * pow(max(dot(n, shine), 0.0), 26.0) * mix(0.16, 0.45, onHead);
    c += float3(0.05, 0.10, 0.10) * pow(max(n.y, 0.0), 3.0) * onHead;
    if (u.prop.y > 0.01) c = litByProp(u, c, q, onHead);
    c += float3(0.30, 0.42, 0.42) * u.hatDoor.z * pow(max(-n.x, 0.0), 2.0);   // the door's light on her side
    // Every word leaves the place of her mouth as a wave of light that spreads over her.
    float far = length(inHead - float3(LIPS, 0.20));
    c = mix(c, EDGE, said(levels, far / 0.60) * mix(1.0, 0.35, ramp(0.10, 0.60, far)) * 0.26);
    if (u.look.w > 0.01) c = warmChest(u, c, q.xy, onHead);
    c *= mix(1.0, u.headSize.w, 0.8);
    if (onHead > 0.5 && inHead.z > 0) c = face(u, levels, c, inHead.xy);
    return min(c, 1.0);
}

/// Her along one look into the room: her colour and how much of the pixel she covers. `near` is how
/// close the look came to her, for the light around her.
inline float4 her(constant SandyUniforms &u, constant float *levels, float3 o, float3 d, float pixel, int steps,
                  thread float &near) {
    near = 9;
    float3 m = o - (u.stand.xyz + float3(0, 0.40, 0.05) * SIZE);   // only inside the ball she fits in
    float along = dot(m, d), h = along * along - dot(m, m) + 0.74 * 0.74 * SIZE * SIZE;
    if (h < 0) return float4(0);
    float at = max(-along - sqrt(h), 0.0), end = sqrt(h) - along;
    if (end <= 0) return float4(0);
    float best = at, close = 9;
    bool hit = false, onProp = false;
    for (int i = 0; i < steps && !hit; i++) {
        float2 s = scene(u, o + d * at);
        float r = s.x / (pixel * at);
        if (r < close) { close = r; best = at; onProp = s.y > 0.5; }
        near = min(near, s.x);
        hit = s.x < 0.0006;
        if (at > end) break;
        at += s.x;
    }
    float cover = hit ? 1.0 : saturate(1 - close * 0.9);
    if (cover <= 0) return float4(0);
    return float4(skin(u, levels, o + d * best, d, onProp), cover);
}

#endif
