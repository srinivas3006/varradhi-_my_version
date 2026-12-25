#include <flutter/runtime_effect.glsl>

uniform vec2 sizePx;
uniform float bend;
uniform float incoming;
uniform float arc;
uniform float first;
uniform float second;
uniform float lift;
uniform float reverseInput;
uniform sampler2D page;
out vec4 fragColor;

// Inverse projection. Both pages use the same hinge and moving edge.
// The upper sheet paints a pixel of bleed under the lower sheet's edge.
void main() {
  vec2 uv = FlutterFragCoord().xy / sizePx;
  float x = 2.0*uv.x-1.0;
  // Retain the original bottom curl. The binding relaxes to a straight
  // line as the other face opens, so the photograph does not stay bowed.
  float curl = bend*(1.0-smoothstep(0.0,0.65,second));
  float hinge = 0.5 + arc*curl*(1.0-x*x);
  float edge = mix(1.0, hinge, first)*(1.0-second);
  float pixel = 1.0/sizePx.y;
  bool lower = incoming > 0.5;
  if ((lower && uv.y < edge-pixel) || (!lower && uv.y > edge+pixel)) {
    fragColor = vec4(0.0);
    return;
  }

  // At first the bottom of the upper sheet rolls up. Beyond edge-on
  // the top of the lower sheet unfurls. Mirror distances about the hinge.
  float dir = lower ? -1.0 : 1.0;
  float span = lower ? hinge : 1.0-hinge;
  float d = (uv.y-hinge)*dir;
  float fold = lower ? 1.0-second : first;
  float fraction = clamp(d/max(pixel, abs(edge-hinge)), 0.0, 1.0);
  float depth = fraction*fold*(1.0-fraction);
  float perspective = clamp(sizePx.y/sizePx.x, 1.0, 2.6)*0.16;
  if (lower && d > 0.0) {
    // Invert a perspective-projected leaf. The spine is fixed and the
    // free edge is closest to the viewer. Both axes share the same depth.
    float z = 0.34*perspective*lift;
    float scale = 1.0-z*fraction;
    uv.x = 0.5+(uv.x-0.5)*scale;
    uv.y = hinge-span*fraction*(1.0-z)/scale;
  } else if (d > 0.0) {
    float projected = fraction/(1.0+perspective*fold*(1.0-fraction));
    uv.y = hinge+dir*span*projected;
    uv.x = 0.5+(uv.x-0.5)/(1.0+perspective*depth);
  }
  float shadow = max(0.0,1.0-abs(FlutterFragCoord().y/sizePx.y-edge)*15.0);
  float light = 1.0-bend*(0.16*shadow*shadow+0.36*depth);
  // Shade only the moving face and its cast shadow. Leave the revealed
  // lower page undimmed. Fade the light at edge-on and at rest.
  float turn = 2.0*second*lift;
  if (lower && d > 0.0) {
    light = 1.0-turn*(0.22-0.10*fraction);
  } else if (!lower && second > 0.0) {
    float penumbra = max(0.0,1.0-(edge-uv.y)/(0.035+0.12*lift));
    light *= 1.0-0.27*turn*penumbra*penumbra;
  }
  vec2 inset = 0.5/sizePx;
  uv = clamp(uv, inset, vec2(1.0)-inset);
  // Only the source texture changes orientation. The hinge, mask and
  // shadow always use the original screen coordinates.
  if (reverseInput > 0.5) uv.y = 1.0-uv.y;
  vec4 color = texture(page, uv);
  float alpha = lower ? smoothstep(edge-0.5*pixel, edge+0.5*pixel, FlutterFragCoord().y/sizePx.y) : 1.0;
  fragColor = vec4(color.rgb*light, color.a)*alpha;
}
