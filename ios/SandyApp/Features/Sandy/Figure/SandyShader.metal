// Sandy, drawn: her body as a soft shape of glass, what she holds, the sign beside her head, her
// light on the floor and her reflection in it. It draws her alone, over the still picture of her home
// (`SandyHome`) or over the app's own screen. The numbers come from SandyRig through SandyPainter.

#include "SandyBody.h"
#include "SandySigns.h"

struct SandyPixel {
    float4 position [[position]];
};

/// One triangle over the whole picture.
vertex SandyPixel sandyVertex(uint i [[vertex_id]]) {
    return { float4(float2(i & 1, i >> 1) * 4 - 1, 0, 1) };
}

/// The colours of the rainbow, a third of the way round from each other.
inline float3 rainbow(float x) { return 0.5 + 0.5 * cos(6.2832 * (float3(0, 0.33, 0.67) + x)); }

/// What she draws on her wall, up to where her hand is.
inline float3 wallLight(constant SandyUniforms &u, constant float4 *line, float2 at, float pixel) {
    float2 p = (at - u.wall.xy) / u.wall.z;
    if (abs(p.x - 0.5) >= 0.32 || abs(p.y - 0.46) >= 0.30) return float3(0);
    float along = 0, light = 9, green = 9;
    pixel /= u.wall.z;
    for (int i = 1; i < int(u.ink.z); i++) {
        float2 a = line[i - 1].xy, b = line[i].xy;
        float l = length(b - a), f = saturate((u.ink.x - along) / max(l, 0.0001));
        along += l;
        if (line[i].z < 0.5 || f <= 0) continue;
        float d = segment(p, a, mix(a, b, f));
        if (line[i].z > 1.5) green = min(green, d);
        else light = min(light, d);
    }
    float3 c = float3(0.80, 0.96, 1) * ramp(0.0085 + pixel, 0.0085 - pixel, light)
        + float3(0.06, 0.26, 0.50) * exp(-light * 26);
    c = mix(c * (green < 0.05 ? 0.6 : 1.0), float3(0.42, 1, 0.62), ramp(0.0135 + pixel, 0.0135 - pixel, green));
    return (c + float3(0.02, 0.42, 0.18) * exp(-green * 22)) * u.ink.y;
}

/// The rings of light she stands in; dancing, more of them run out in colours.
inline float3 rings(constant SandyUniforms &u, float r, float away) {
    float t = u.stand.w, disco = u.hatDoor.w;
    float3 c = float3(0);
    for (int i = 0; i < 2; i++) {
        float q = abs(r - (i == 0 ? 0.225 : 0.325) - 0.006 * sin(t * 1.4 + i * 2));
        c += mix(mix(GLOW, LINE, 0.45), 1.25 * rainbow(t * 0.5 + i * 0.35), disco) * (i == 0 ? 0.75 : 0.38)
            * away * u.headSize.w * (ramp(0.0085, 0.001, q) + 0.28 * exp(-q * 46));
    }
    if (disco < 0.01) return c;
    for (int i = 0; i < 3; i++) {
        float f = fract(t + i / 3.0), q = abs(r - 0.20 - 0.62 * f);
        c += rainbow(floor(t + i / 3.0) * 0.21 + i * 0.33) * disco * 0.80 * (1 - f) * (1 - f)
            * (ramp(0.012, 0.002, q) + 0.35 * exp(-q * 30));
    }
    return c;
}

/// The light round her, in the colour of what she holds or feels. `p` is from the middle of her head.
inline float3 aura(constant SandyUniforms &u, float2 p, float near) {
    float3 k = GLOW;
    if (holds(u, heartProp)) {
        k = mix(k, PINK * float3(0.8, 0.5, 1), 0.45 * u.prop.y * u.prop.z * ramp(0.32, 0.05, length(p + float2(0, 0.29))));
    }
    k = mix(k, float3(1, 0.58, 0.22), u.look.w * 0.62 * ramp(0.42, 0.08, length(p + float2(0, 0.26))));
    return k * (0.60 * exp(-near * 30) + 0.20 * max(exp(-near * 8) - 0.20, 0.0)) * u.headSize.w;
}

/// A pale sign goes blue on a light screen, or it could not be seen there.
inline float3 onLight(float4 sign) {
    float pale = min(sign.r, min(sign.g, sign.b)) / max(sign.a, 0.01);
    return mix(float3(1), float3(0.16, 0.50, 0.98), ramp(0.48, 0.75, pale));
}

/// The door opens at the left edge of the picture. `x` and `y` are in the picture, 0 in its middle.
inline float3 doorLight(float2 at, float open) {
    float e = at.x + 0.5 - 0.085 * open;
    float tall = ramp(-0.215, -0.200, at.y) * ramp(0.36, 0.33, at.y);
    return float3(0.45, 0.78, 1) * open
        * (tall * ramp(0.003, -0.003, e) * (0.55 + 0.40 * ramp(-0.05, 0, e))
           + 0.42 * ramp(-0.30, -0.12, at.y) * ramp(0.48, 0.25, at.y) * exp(-max(e, 0.0) * 13));
}

/// The floor of her home where a look along `d` meets it: her shadow, her light, the rings, her
/// reflection. `light` is added to and the return is how dark the floor gets.
inline float floorLight(constant SandyUniforms &u, constant float *levels, float3 o, float3 d, float pixel,
                        thread float3 &light) {
    float far = (FLOOR - o.y) / d.y;
    float3 p = o + d * far;
    if (d.y >= 0 || far <= 0 || p.z <= -1.94 || abs(p.x) >= 1.21) return 0;
    float high = u.stand.y - FLOOR, r = length((p - u.stand.xyz).xz) / SIZE, away = 1 / (1 + high * 9);
    light += GLOW * 0.42 * u.headSize.w * exp(-r * r * 9) * away + rings(u, r, away);
    if (u.cheek.w < 0.5) return 0;   // no home behind her, so no floor to darken or to mirror her
    float open = u.hatDoor.z;
    if (open > 0.01) {
        float2 l = p.xz - float2(-1.25, -1.05);
        light += float3(0.55, 0.80, 1) * open * 0.62
            * ramp(0.10 + 0.42 * open, 0, abs(l.y / (l.x + 0.05) - 0.42)) * exp(-l.x * 1.15);
    }
    float near;
    float4 mirrored = her(u, levels, p, float3(d.x, -d.y, d.z), pixel * 1.6 + 0.0004, 34, near);
    light = light * (1 - mirrored.a * 0.35) + mirrored.rgb * mirrored.a * 0.20;
    return max(0.55 * exp(-r * r * 26) * away, mirrored.a * 0.45);
}

fragment float4 sandyFragment(SandyPixel in [[stage_in]], constant SandyUniforms &u [[buffer(0)]],
                              constant float *levels [[buffer(1)]], constant float4 *line [[buffer(2)]]) {
    // In the picture of her home, 0 in its middle, 1 from side to side, up is up.
    float2 at = u.view.xy + float2(in.position.x / u.view.w - 0.5, 0.5 - in.position.y / u.view.w) * u.view.z;
    float pixel = u.view.z / u.view.w;
    // The still camera, the same as the room picture's.
    const float3 camera = float3(0, 0.10, 2.1);
    float3 d = normalize(float3(at * 1.06 / 1.20 + float2(0, -0.075), 0) - camera), o = camera + float3(0, 0.03, 0);
    float wide = 1.06 / 1.20 * pixel / 2.1, near;

    float4 body = her(u, levels, o, d, wide, 72, near);
    float2 p = (at - u.top.xy) / u.top.z;                        // from the middle of her head, in her units
    float3 light = aura(u, p, near);
    if (u.shelf.z > 0.01) {                                      // the light of her glass on the shelf
        float2 l = (at - u.shelf.xy) / float2(0.115, 0.085);
        light += float3(0.16, 0.50, 0.95) * u.shelf.z * 0.80 * exp(-dot(l, l) * 1.7);
    }
    if (u.ink.y > 0.01) light += wallLight(u, line, at, pixel);
    float2 lips = turned(LIPS, -u.look.z);
    float voice = length(p - turned(LIPS, -u.look.z - u.head.w));   // her voice in the room, so soft you just see it
    light += GLOW * 0.30 * u.voice.y * said(levels, voice / 0.60) * exp(-voice * voice * 5);
    float dark = floorLight(u, levels, o, d, wide, light);
    if (u.hatDoor.z > 0.01) light += doorLight(at, u.hatDoor.z);
    if (u.cheek.w < 0.5) {   // no edge of the drawing shows on the app's screen
        float2 out = abs(at - u.view.xy) / u.view.z;
        light *= ramp(0.50, 0.36, out.x) * ramp(0.50, 0.36, out.y);
    }

    float4 c = float4(mix(light, body.rgb, body.a), mix(dark, 1.0, body.a));
    float soft = pixel / u.top.z * 0.75;
    float4 hat = hatColour(u, p, soft);
    c = float4(c.rgb * (1 - hat.a) + hat.rgb, c.a * (1 - hat.a) + hat.a);
    float4 sign = signColour(u, p, lips, soft, body.a);
    if (u.cheek.w < -0.5) sign.rgb *= onLight(sign);
    c = float4(min(c.rgb * (1 - sign.a) + sign.rgb, 1.0), c.a * (1 - sign.a) + sign.a);
    // Over her home the light is added to the picture. Over the app's screen, light or dark, it is a
    // veil of its own colour.
    if (u.cheek.w < 0.5) c.a = max(c.a, max(c.r, max(c.g, c.b)));
    return c;
}
