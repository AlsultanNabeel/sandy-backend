#ifndef SandySigns_h
#define SandySigns_h

// The signs beside her head and the hats on it, drawn flat over the picture. The numbers are the
// table's `signs` and `hats`.

#include "SandyShapes.h"

enum SandySign {
    noSign, raysSign, rainSign, dotsSign, heartsSign, zzzSign, ticksSign, questionSign, exclaimSign, exclaimsSign,
    angerSign, grumpSign, confettiSign, sweatSign, notesSign, starSign, swirlSign, puffSign, earSign, sparklesSign,
    motesSign, moonSign, dropSign, orbitSign, flySign, bubbleSign, achooSign, breathSign, snowSign, shootSign,
    bulbSign, glintSign
};

constant float3 WHITE(0.80, 0.97, 1.0), SKY(0.62, 0.92, 1.0), GOLD(1.0, 0.82, 0.35);

/// One sign on its way to the picture.
struct Sign {
    float4 c;       // the picture of it so far
    float2 p;       // the point, in her units from the middle of her head
    float t;        // the time
    float shown;    // how much of it there is
    float pop;      // it grows as it comes
    float tilt;     // her head on its side
    float2 at;      // where a moving one is
    float along;    // and how far along
    float fallen;
    float pixel;
    bool overHer;   // she is at this point, so what is behind her does not show

    void add(float d, float3 k, float much) { lay(c, d, k, much, pixel); }
    void add(float d, float3 k) { lay(c, d, k, shown, pixel); }
    /// Light alone, `much` of it.
    void shine(float3 k) { c.rgb += k * shown; }
};

// ─── Shapes only the signs use ───

inline float letterZ(float2 p, float s) {
    p /= s;
    return min(min(segment(p, float2(-0.5, 0.5), float2(0.5, 0.5)), segment(p, float2(-0.5, -0.5), float2(0.5, -0.5))),
               segment(p, float2(0.5, 0.5), float2(-0.5, -0.5))) * s - 0.17 * s;
}

inline float exclamation(float2 p) {
    float h = saturate((p.y + 0.022) / 0.080);
    return min(length(p - float2(0, -0.022 + 0.080 * h)) - mix(0.0095, 0.0190, h),
               length(p + float2(0, 0.064)) - 0.0150);
}

/// A quarter of a circle is missing at the lower left of `q`; its ends are round.
inline float openRing(float2 q) {
    return q.x < 0 && q.y < 0 ? min(length(q - float2(-0.040, 0)), length(q - float2(0, -0.040)))
                              : abs(length(q) - 0.040);
}

inline float questionMark(float2 p) {
    float d = min(openRing(p - float2(0, 0.040)), segment(p, float2(0), float2(0, -0.022)));
    return min(d - 0.0125, length(p + float2(0, 0.064)) - 0.0155);
}

/// The cross of a vein: four quarter circles, their backs to the middle.
inline float vein(float2 p) {
    p = abs(p);
    if (p.y > p.x) p = p.yx;
    float2 q = p - 0.058;
    float d = q.x < 0 && q.y < 0 ? abs(length(q) - 0.040)
                                 : min(length(q - float2(-0.040, 0)), length(q - float2(0, -0.040)));
    return d - 0.0085;
}

inline float twinkle(float2 p, float r) {
    float2 a = abs(p) / r;
    return max((sqrt(a.x) + sqrt(a.y) - 1) * r * 0.45, (length(p) - r) * 0.8);
}

inline float cloud(float2 q) {
    float d = min(min(length(q - float2(-0.062, -0.004)) - 0.040, length(q - float2(0.068, -0.006)) - 0.038),
                  min(length(q - float2(-0.012, 0.030)) - 0.054, length(q - float2(0.040, 0.018)) - 0.040));
    return min(d, max(abs(q.y + 0.024) - 0.020, abs(q.x - 0.003) - 0.066));
}

/// It comes over the first `in` of its way and goes over what is left after `out`.
inline float passing(float f, float in, float out) { return ramp(0, in, f) * ramp(1, out, f); }

// ─── What she feels ───

/// Short lines of light round her head: `count` of them, the middle one at `from + step * i`.
inline void rays(thread Sign &s) {
    float2 q = turned(s.p, s.tilt);
    for (int i = 0; i < 7; i++) {
        float a = (i - 3) * 0.36, g = 0.75 + 0.25 * sin(s.t * 9 + i * 2.1);
        float2 v = float2(sin(a) * 1.22, cos(a)), b = normalize(v * float2(0.8, 1)), from = v * float2(0.285, 0.232);
        s.add(segment(q, from, from + b * ((i % 2 == 0 ? 0.074 : 0.050) * g * s.shown + 0.001)) - 0.0112, WHITE);
    }
}

inline void ticks(thread Sign &s) {
    float2 q = turned(s.p, s.tilt);
    for (int i = 0; i < 3; i++) {
        float a = -0.98 + 0.27 * i, g = 0.8 + 0.2 * sin(s.t * 7 + i * 1.7);
        float2 v = float2(sin(a) * 1.20, cos(a)), from = v * float2(0.310, 0.262);
        s.add(segment(q, from, from + normalize(v) * ((i == 1 ? 0.080 : 0.056) * g * s.shown + 0.001)) - 0.0112, WHITE);
    }
}

inline void rain(thread Sign &s) {
    float2 q = (s.p - float2(0.235, 0.335 + 0.006 * sin(s.t * 1.3))) / (1.28 * s.pop);
    for (int i = 0; i < 5; i++) {
        float x = i - 2, f = fract(s.t * 0.85 + x * 0.37);
        float2 a = float2(x * 0.036, -0.052 - 0.115 * f);
        s.add(segment(q, a, a - float2(0.004, 0.022)) - 0.0055, float3(0.45, 0.82, 1), s.shown * passing(f, 0.15, 0.75));
    }
    s.add(cloud(q), mix(float3(0.34, 0.50, 0.84), float3(0.72, 0.84, 1), ramp(-0.04, 0.08, q.y)));
}

inline void dots(thread Sign &s) {
    float2 q = (s.p - float2(0.375, 0.170)) / 1.35;
    for (int i = 0; i < 3; i++) {
        float w = wrap(s.t * 0.8, 1.5), f = w - i * 0.28, g = ramp(0, 0.18, f) * ramp(1.5, 1.3, w);
        float2 at = float2((i - 1) * 0.062, 0.012 * sin(min(max(f, 0.0) * 7, 3.14)));
        s.add(length(q - at) - 0.0185 * max(g, 0.01), WHITE, s.shown * g);
    }
}

inline void hearts(thread Sign &s) {
    for (int i = 0; i < 5; i++) {
        float n = i, f = fract(s.t * 0.24 + n * 0.2), x = (i % 2 == 0 ? 1 : -1) * (0.330 + 0.055 * fract(n * 0.38));
        float2 q = s.p - float2(x + 0.018 * sin(s.t * 1.7 + n * 2), -0.10 + 0.42 * f);
        float size = (0.064 + 0.026 * fract(n * 0.61)) * ramp(0, 0.2, f);
        q = turned(q, 0.25 * sin(s.t + n * 3));
        s.add(heart(q / max(size, 0.01) + float2(0, 0.55)) * size - 0.003, PINK, s.shown * passing(f, 0.12, 0.75));
    }
}

inline void zzz(thread Sign &s) {
    for (int i = 0; i < 3; i++) {
        float f = fract(s.t * 0.20 + i / 3.0);
        float2 q = s.p - float2(0.215 + 0.215 * f + 0.012 * sin(f * 9), 0.165 + 0.350 * f);
        s.add(letterZ(turned(q, -0.12), 0.042 + 0.046 * f), SKY, s.shown * passing(f, 0.14, 0.82));
    }
}

inline void sweat(thread Sign &s) {
    float f = fract(s.t * 0.42);
    float2 q = turned((s.p - float2(0.300, 0.185 - 0.10 * f * f)) / 1.95, 0.18);
    float h = saturate(q.y / 0.060);
    s.add(length(q - float2(0, 0.060 * h)) - mix(0.0235, 0.002, h), float3(0.45, 0.82, 1),
          s.shown * passing(f, 0.15, 0.8));
}

inline void swirl(thread Sign &s) {
    float2 q = (s.p - float2(0.345, 0.190)) / 1.15;
    const float turn = 0.0215;
    float r = length(q), g = r / turn - (atan2(q.y, q.x) + s.t * 2.4) / 6.2832;
    float d = 0.5 * turn - abs(fract(g) - 0.5) * turn;
    s.add(max(d - 0.0050, r - 0.062), SKY);
}

inline void puff(thread Sign &s) {
    for (int i = 0; i < 3; i++) {
        float f = fract(s.t * 0.55 + i / 3.0);
        float2 q = s.p - float2(-0.16 - 0.30 * f, -0.135 - 0.030 * f + 0.02 * i);
        s.add(abs(length(q) - 0.018 - 0.034 * f) - 0.0045, SKY, s.shown * 0.9 * passing(f, 0.2, 0.5));
    }
}

/// Waves of sound go in at her ear.
inline void ear(thread Sign &s) {
    float2 q = s.p - float2(0.372, 0.035);
    for (int i = 0; i < 3; i++) {
        float f = fract(-s.t * 0.55 + i / 3.0), r = 0.055 + 0.110 * f, d = abs(length(q) - r);
        if (abs(atan2(q.y, q.x) - 0.25) > 0.62) d = min(length(q - r * way(0.87)), length(q - r * way(-0.37)));
        s.add(d - 0.0085, WHITE, s.shown * passing(f, 0.25, 0.75));
    }
}

inline void notes(thread Sign &s) {
    for (int i = 0; i < 3; i++) {
        float n = i, f = fract(s.t * 0.30 + n / 3), x = i == 1 ? -1 : 1;
        float2 q = s.p - float2(x * (0.30 + 0.11 * f) + 0.02 * sin(f * 11), 0.05 + 0.34 * f);
        q = turned(q, 0.25 * sin(s.t * 2 + n)) / 1.25;
        float d = ellipsoid(float3(turned(q + float2(0.012, 0.030), -0.4), 0), float3(0.0205, 0.0150, 0.02));
        d = min(d, segment(q, float2(0.006, -0.028), float2(0.006, 0.044)) - 0.0050);
        d = min(d, segment(q, float2(0.006, 0.044), float2(0.034, 0.022)) - 0.0068);
        s.add(d, i == 1 ? float3(0.70, 0.60, 1) : SKY, s.shown * passing(f, 0.14, 0.78));
    }
}

/// Her star; when it goes out it falls and greys.
inline void wishingStar(thread Sign &s) {
    float f = s.fallen;
    float2 o = float2(0.360 + 0.030 * f, 0.262 - 0.80 * f * f), q = turned(s.p - o, f * 2.6 + 0.12 * sin(s.t * 1.6));
    float much = s.shown * ramp(1, 0.86, f);
    for (int i = 0; i < 8; i++) {
        float2 v = way(i * 0.7854 + s.t * 0.25);
        float d = segment(s.p - o, v * 0.098, v * (0.122 + 0.012 * sin(s.t * 5 + i * 2))) - 0.0055;
        s.add(d, float3(1, 0.86, 0.45), much * ramp(0.12, 0, f));
    }
    s.add(star(q, 0.078 * s.pop) - 0.006, mix(float3(1, 0.80, 0.30), float3(0.30, 0.40, 0.62), ramp(0, 0.35, f)), much);
}

inline void sparkles(thread Sign &s) {
    const float2 at[4] = { float2(-0.375, 0.150), float2(0.375, 0.205), float2(0.400, -0.060), float2(-0.340, -0.110) };
    for (int i = 0; i < 4; i++) {
        float g = pow(max(sin(s.t * 1.7 + i * 1.9), 0.0), 0.7);
        s.add(twinkle(s.p - at[i], (i < 2 ? 0.085 : 0.058) * max(g, 0.05)), WHITE, s.shown * g);
    }
}

inline void glint(thread Sign &s) {
    float2 q = turned(s.p, s.tilt) - float2(0.232, 0.095);
    s.add(twinkle(turned(q, 0.25 * s.shown), 0.110 * sin(3.1416 * saturate(s.shown * 0.62))), WHITE);
    s.add(twinkle(q - float2(0.070, 0.062), 0.050 * s.shown), SKY);
}

inline void bulb(thread Sign &s) {
    float2 q = (s.p - float2(0.350, 0.262)) / s.pop;
    float g = 0.85 + 0.15 * sin(s.t * 9);
    s.shine(float3(1, 0.70, 0.22) * 0.38 * g * exp(-dot(q, q) * 70));
    float neck = box(float3(q - float2(0, -0.052), 0), float3(0.021, 0.022, 0.02), 0.004);
    s.add(melt(length(q) - 0.052, neck, 0.030), float3(1, 0.86, 0.42));
    s.add(box(float3(q - float2(0, -0.088), 0), float3(0.021, 0.014, 0.02), 0.005), SKY * 0.85);
    s.add(min(segment(q, float2(-0.016, -0.004), float2(0, -0.022)),
              segment(q, float2(0.016, -0.004), float2(0, -0.022))) - 0.0036, float3(0.75, 0.42, 0.05));
    for (int i = 0; i < 5; i++) {
        float2 v = way(1.5708 + (i - 2) * 0.70);
        s.add(segment(q, v * 0.076, v * (0.100 + 0.010 * g)) - 0.0062, float3(1, 0.90, 0.55));
    }
}

// ─── What is in the air round her ───

inline void confetti(thread Sign &s) {
    const float3 colours[4] = { float3(1, 0.45, 0.85), float3(1, 0.80, 0.30), float3(0.35, 0.92, 1),
                                float3(0.66, 0.48, 1) };
    for (int i = 0; i < 30; i++) {
        float n = i, h = fract(n * 0.618), g = fract(n * 0.377), f = fract(s.t * (0.30 + 0.16 * g) + h);
        if (h < 0.7 && s.overHer) continue;
        float2 q = s.p - float2((fract(n * 0.7549 + 0.13 * (i / 7)) - 0.5) * 1.14 + 0.03 * sin(s.t * 2 + n),
                                0.52 - 0.95 * f);
        q = turned(q, s.t * (1.5 + 2 * g) * (g > 0.5 ? 1 : -1) + n);
        float2 b = abs(q) - float2(0.0215, 0.0095 * abs(cos(s.t * 4 + n)) + 0.0025);
        s.add(max(b.x, b.y), colours[i % 4], s.shown * passing(f, 0.06, 0.85));
    }
}

inline void motes(thread Sign &s) {
    for (int i = 0; i < 9; i++) {
        float n = i, f = fract(s.t * 0.17 + n * 0.618), x = (fract(n * 0.377 + 0.1) - 0.5) * 1.02;
        if (s.overHer && i % 3 != 0) continue;
        float2 q = s.p - float2(x + 0.025 * sin(s.t * 1.1 + n * 2), -0.34 + 0.72 * f);
        s.add(length(q) - 0.0125 - 0.0085 * fract(n * 0.73), float3(1, 0.80, 0.42),
              s.shown * passing(f, 0.2, 0.6) * (0.80 + 0.20 * sin(s.t * 3 + n * 1.7)));
    }
}

inline void snow(thread Sign &s) {
    for (int i = 0; i < 11; i++) {
        if (s.overHer && i % 4 != 0) continue;
        float n = i, h = fract(n * 0.618), f = fract(s.t * (0.16 + 0.08 * h) + n * 0.377), d = 9;
        float2 q = s.p - float2((fract(n * 0.7549) - 0.5) * 1.10 + 0.030 * sin(s.t * 1.4 + n * 2), 0.46 - 0.86 * f);
        q = turned(q, s.t * 0.7 + n);
        for (int j = 0; j < 3; j++) {
            float2 v = way(j * 1.0472) * (0.024 + 0.012 * h);
            d = min(d, segment(q, -v, v));
        }
        s.add(d - 0.0044, WHITE, s.shown * passing(f, 0.12, 0.80));
    }
}

inline void moon(thread Sign &s) {
    float2 q = turned((s.p - float2(0.375, 0.250 + 0.008 * sin(s.t * 1.1))) / s.pop, -0.35);
    s.add(max(length(q) - 0.088, 0.074 - length(q - float2(0.040, 0.012))), float3(1, 0.86, 0.48));
    const float2 at[3] = { float2(0.300, 0.385), float2(0.470, 0.120), float2(-0.360, 0.300) };
    for (int i = 0; i < 3; i++) {
        s.add(twinkle(s.p - at[i], 0.050 * (0.75 + 0.25 * sin(s.t * 2 + i * 2))), float3(1, 0.93, 0.72));
    }
}

/// Stars go round her head.
inline void orbit(thread Sign &s) {
    float2 p = turned(s.p, s.tilt);
    for (int i = 0; i < 4; i++) {
        float a = s.t * 3.4 + i * 1.5708;
        if (sin(a) > 0 && s.overHer) continue;
        float2 q = p - float2(0.335 * cos(a), 0.200 + 0.070 * sin(a));
        s.add(star(turned(q, s.t * 2 + i), 0.036 * (1 - 0.25 * sin(a))) - 0.004, i % 2 == 0 ? GOLD : SKY);
    }
}

/// Stars fall behind her.
inline void shootingStars(thread Sign &s) {
    if (s.overHer) return;
    const float2 v = normalize(float2(1, -0.42));
    for (int i = 0; i < 4; i++) {
        float n = i, w = s.t * 0.42 + n * 0.27, f = fract(w), h = fract(sin(floor(w) * 12.7 + n * 4.1) * 43.7);
        float2 o = mix(float2(-0.62, 0.44 + 0.16 * h), float2(0.70, -0.02 + 0.20 * h), f);
        float much = s.shown * passing(f, 0.15, 0.78), g = saturate(dot(o - s.p, v) / 0.24);
        s.add(segment(s.p, o - v * 0.24, o) - mix(0.0085, 0.001, g),
              mix(float3(1, 0.93, 0.70), float3(0.35, 0.70, 1), g), much * (1 - g * 0.8));
        s.add(star(turned(s.p - o, s.t * 2 + n), 0.032) - 0.003, float3(1, 0.90, 0.58), much);
    }
    for (int i = 0; i < 7; i++) {
        float n = i;
        float2 at = float2((fract(n * 0.618) - 0.5) * 1.15, 0.10 + 0.42 * fract(n * 0.377 + 0.2));
        s.add(twinkle(s.p - at, 0.034), WHITE, s.shown * (0.5 + 0.5 * sin(s.t * 2.6 + n * 1.9)));
    }
}

// ─── What moves by itself ───

/// A drop of light on her hand.
inline void drop(thread Sign &s) {
    float2 q = s.p - turned(s.at, -s.tilt);
    float r = (0.020 + 0.012 * s.along) * (1 + 0.06 * sin(s.t * 6));
    s.add(length(q) - r, float3(0.55, 0.92, 1));
    s.add(length(q - float2(-0.3, 0.35) * r) - r * 0.32, float3(1));
    s.shine(SKY * 0.35 * exp(-dot(q, q) * 240));
}

/// A little light with wings.
inline void firefly(thread Sign &s) {
    float2 q = s.p - s.at;
    for (int i = 0; i < 4; i++) {
        float f = i * 0.05;
        float2 b = s.at + float2(0.030 * sin(s.t * 5 - f * 24), -0.016 * (i + 1) + 0.012 * cos(s.t * 6 - f * 30));
        s.add(length(s.p - b) - 0.0062 + 0.0010 * i, float3(1, 0.82, 0.40), s.shown * (0.42 - 0.09 * i));
    }
    float2 wing = turned(float2(abs(q.x), q.y), 0.65) - float2(0.022, 0.004);
    float beat = 0.35 + 0.65 * abs(sin(s.t * 38));
    s.add((length(wing / float2(1, 0.52 * beat + 0.1)) - 0.0205) * 0.5, float3(0.72, 0.93, 1), s.shown * 0.85);
    s.add(length(q * float2(1, 0.82)) - 0.0150, float3(1, 0.90, 0.55));
    s.shine(float3(1, 0.66, 0.20) * 0.42 * exp(-dot(q, q) * 170));
}

/// A bubble she blows; it pops as it goes.
inline void bubble(thread Sign &s) {
    float r = 0.112 * s.along + 0.004, popped = s.along > 0.8 ? 1 - s.shown : 0;
    float2 middle = s.at + float2(0, -0.5 * r), q = (s.p - middle) / (1 + 0.35 * popped);
    q *= 1 + float2(0.035, -0.035) * sin(s.t * 6);
    float d = length(q), f = ramp(s.pixel, -s.pixel, d - r) * s.shown, e = ramp(0.55, 1, d / r);
    float3 oil = 0.55 + 0.45 * cos(float3(0, 2.1, 4.2) + atan2(q.y, q.x) * 1.5 + d * 22 + s.t * 1.2);
    float3 k = mix(float3(0.35, 0.75, 1), oil, 0.45);
    s.c.rgb = mix(s.c.rgb, s.c.rgb * 0.80 + k * (0.10 + 0.55 * e * e), f);
    s.c.a = max(s.c.a, f * (0.12 + 0.6 * e * e));
    s.add(abs(d - r) - 0.0034, float3(0.86, 0.97, 1));
    s.add((length(turned(q - float2(-0.42, 0.46) * r, 0.7) / float2(1, 0.48)) - 0.20 * r) * 0.6, float3(1), s.shown * 0.9);
    if (popped < 0.01) return;
    for (int i = 0; i < 8; i++) {
        float2 v = way(i * 0.7854 + 0.3);
        s.add(segment(s.p - middle, v * (r + 0.02 + 0.06 * popped), v * (r + 0.05 + 0.07 * popped)) - 0.0055, WHITE);
    }
}

/// What a sneeze blows out, from where her mouth would be.
inline void achoo(thread Sign &s, float2 lips) {
    float f = s.along;
    for (int i = 0; i < 14; i++) {
        float n = i;
        float2 v = way(-1.5708 + (n - 6.5) * 0.20) * float2(1.25, 0.75);
        float2 q = s.p - lips - v * (0.08 + (0.16 + 0.26 * fract(n * 0.618 + 0.2)) * f);
        s.add(length(q) - (0.0085 + 0.0095 * fract(n * 0.377)) * (1 - 0.4 * f), i % 3 == 0 ? WHITE : SKY,
              s.shown * ramp(0.02, 0.2, f) * ramp(1, 0.80, f));
    }
    for (int i = 0; i < 6; i++) {
        float2 v = way(-1.5708 + (i - 2.5) * 0.46) * float2(1.25, 0.75);
        s.add(segment(s.p - lips, v * (0.10 + 0.16 * f), v * (0.14 + 0.26 * f)) - 0.0075, WHITE,
              s.shown * ramp(0.02, 0.15, f) * ramp(0.95, 0.55, f));
    }
}

inline void breath(thread Sign &s, float2 lips) {
    for (int i = 0; i < 3; i++) {
        float n = i, f = saturate(s.along * 1.35 - n * 0.16), r = 0.020 + 0.040 * f * (1 - 0.18 * n);
        float2 q = s.p - lips - float2(0.07 + 0.30 * f, -0.030 - 0.020 * n + 0.055 * f * f), side = float2(0.9, -0.25) * r;
        float d = min(length(q) - r, min(length(q - side) - r * 0.72, length(q + side) - r * 0.70));
        s.add(d, float3(0.70, 0.90, 1), s.shown * 0.80 * passing(f, 0.12, 0.55));
    }
}

// ─── The one she shows ───

/// A point beside her head, for the signs that stay in one place there.
inline float2 besideHead(thread Sign &s) { return turned(s.p - float2(0.335, 0.205), -0.14) / (1.35 * s.pop); }

inline void mark(thread Sign &s, SandySign sign) {
    float2 q = besideHead(s);
    if (sign == questionSign) {
        s.add(questionMark(q + float2(0, 0.006 * sin(s.t * 2.2))), SKY);
    } else if (sign == exclaimSign) {
        s.add(exclamation((q + float2(0, 0.004 * sin(s.t * 9))) / 1.12), WHITE);
    } else if (sign == exclaimsSign) {
        s.add(exclamation(q + float2(0.030, 0)), WHITE);
        s.add(exclamation(turned(q - float2(0.034, 0.004), -0.10)), WHITE);
    } else if (sign == angerSign) {
        s.add(vein(q * (1 + 0.10 * sin(s.t * 8)) / 1.25), float3(1, 0.16, 0.22));
    } else {
        s.add(vein(turned(q, 0.25) * (1 + 0.05 * sin(s.t * 3)) / 1.1), float3(0.72, 0.86, 1));
    }
}

/// `p` is from the middle of her head, `cover` how much of her is at this point.
inline float4 signColour(constant SandyUniforms &u, float2 p, float2 lips, float pixel, float cover) {
    float shown = u.sign.y;
    if (shown < 0.01) return float4(0);
    Sign s = { float4(0), p, u.stand.w, shown, mix(0.6, 1.0, shown), u.look.z, u.signAt.xy, u.signAt.z, u.sign.z,
               pixel, cover > 0.5 };
    SandySign sign = SandySign(int(u.sign.x));
    switch (sign) {
        case raysSign: rays(s); break;
        case rainSign: rain(s); break;
        case dotsSign: dots(s); break;
        case heartsSign: hearts(s); break;
        case zzzSign: zzz(s); break;
        case ticksSign: ticks(s); break;
        case confettiSign: confetti(s); break;
        case sweatSign: sweat(s); break;
        case notesSign: notes(s); break;
        case starSign: wishingStar(s); break;
        case swirlSign: swirl(s); break;
        case puffSign: puff(s); break;
        case earSign: ear(s); break;
        case sparklesSign: sparkles(s); break;
        case motesSign: motes(s); break;
        case moonSign: moon(s); break;
        case dropSign: drop(s); break;
        case orbitSign: orbit(s); break;
        case flySign: firefly(s); break;
        case bubbleSign: bubble(s); break;
        case achooSign: achoo(s, lips); break;
        case breathSign: breath(s, lips); break;
        case snowSign: snow(s); break;
        case shootSign: shootingStars(s); break;
        case bulbSign: bulb(s); break;
        case glintSign: glint(s); break;
        default: mark(s, sign);
    }
    return s.c;
}

// ─── Hats: q is from where a hat sits ───

inline void partyHat(thread float4 &c, float2 q, float shown, float t, float pixel) {
    q = turned(q - float2(0.055, -0.004), 0.20) / mix(0.4, 1.0, shown);
    const float tall = 0.190;
    float y = q.y + q.x * q.x * 1.6, stripe = fract((q.y + q.x * 0.55) * 13);
    float3 k = stripe < 0.33 ? float3(1, 0.42, 0.84) : stripe < 0.66 ? float3(1, 0.82, 0.34) : float3(0.36, 0.90, 1);
    const float3 cream = float3(1, 0.96, 0.86);
    lay(c, max((abs(q.x) - 0.098 * (1 - y / tall)) * 0.88, -y), k * (0.72 + 0.40 * ramp(0.09, -0.05, q.x)), shown, pixel);
    lay(c, abs(y - 0.004) - 0.0072 + 9 * step(0.099, abs(q.x)), cream, shown, pixel);
    float2 top = q - float2(0, tall);
    lay(c, length(top) - 0.026 - 0.006 * cos(atan2(top.y, top.x) * 9 + t * 2), cream, shown, pixel);
}

inline void nightCap(thread float4 &c, float2 q, float shown, float t, float pixel) {
    q /= mix(0.6, 1.0, shown);
    const float2 a = float2(0, -0.006), b = float2(0.020, 0.180);
    const float2 end = float2(0.255 + 0.012 * sin(t * 1.3), 0.010);
    float2 from = a;
    float d = 9, along = 0, y = q.y + q.x * q.x * 1.6;
    for (int i = 1; i <= 12; i++) {
        float f = i / 12.0;
        float2 to = mix(mix(a, b, f), mix(b, end, f), f), e = to - from;
        float m = saturate(dot(q - from, e) / dot(e, e)), g = (i - 1 + m) / 12;
        float w = length(q - from - e * m) - mix(0.118, 0.018, pow(g, 0.62));
        if (w < d) { d = w; along = g; }
        from = to;
    }
    float3 k = mix(float3(0.36, 0.28, 0.92), float3(0.62, 0.56, 1), ramp(0.48, 0.52, abs(fract(along * 5) - 0.5) * 2));
    lay(c, max(d, 0.006 - y), k * (0.78 + 0.30 * ramp(-0.10, 0.12, q.y)), shown, pixel);
    lay(c, max(abs(y) - 0.021, abs(q.x) - 0.128) - 0.004, float3(0.90, 0.96, 1), shown, pixel);
    lay(c, length(q - from) - 0.031, float3(0.94, 0.98, 1), shown, pixel);
}

inline float4 hatColour(constant SandyUniforms &u, float2 p, float pixel) {
    float4 c = float4(0);
    float shown = u.hatDoor.y;
    if (shown < 0.01) return c;
    float2 q = turned(p, u.look.z) - float2(0.10 * u.look.x, u.headSize.y - 0.022);
    if (u.hatDoor.x < 1.5) partyHat(c, q, shown, u.stand.w, pixel);
    else nightCap(c, q, shown, u.stand.w, pixel);
    return c;
}

#endif
