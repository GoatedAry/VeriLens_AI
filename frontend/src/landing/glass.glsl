// The studio lights are analytical, in display space. No environment textures.
varying vec3 local;
varying vec3 eyeNormal;
varying vec2 screen;

float glow(float x, float w) {
  float s = x/w;
  return 1./(1.+s*s);
}
float line(float x, float w) {
  return glow(x, max(w, .55*fwidth(x)));
}
vec3 dispersion(float x, float w) {
  return vec3(line(x-.002,w),line(x,w),line(x+.002,w));
}

void main() {
  vec3 N = normalize(eyeNormal);
  vec3 V = vec3(0.,0.,1.);
  vec3 R = reflect(-V,N);
  vec3 T = refract(-V,N,1./1.51);
  float fresnel = .04 + .96 * pow(1. - max(N.z,0.), 5.);
  float r = length(local.xy);
  float a = atan(local.y,local.x);
  float rim = smoothstep(.52, .98, r);
  float z = local.z;
  float d = 1. - r;
  float side = 1. - smoothstep(.05,.078,z);
  vec3 blue = vec3(.45,.7,1.);
  vec3 snow = vec3(.83,.93,1.);
  vec3 light = vec3(.004,.008,.015);

  // Broad soft-box reflections and two narrow strips along the convex face.
  float sweep = R.x*.38 + R.y*.78 + R.z*.51;
  float arc = dot(R, normalize(vec3(-.24,.87,-.46)));
  light += blue * (.10 * glow(sweep+.74,.14) + .12 * glow(arc-.67,.15));
  light += snow * (.35 * glow(arc-.82,.032) + .33*glow(arc-.88,.012));
  light += blue * .06 * glow(sweep+.018,.08);
  light += snow * fresnel * (.22 + .21*sin(a*3.)*rim);
  float ribbon = screen.y + screen.x * .85 - .54 + .24 * r*r;
  light += blue * (.11 * glow(ribbon,.13) + .06 * glow(ribbon-.14,.05));
  light += snow * .13 * glow(ribbon-.26,.14) * smoothstep(.05,.25,ribbon);

  // Project a second rim through the optical glass, with a small spectral offset.
  vec2 back = local.xy - vec2((z+.078)*1.31,0.);
  float inside = 1.-length(back);
  float az = atan(back.y,back.x);
  float reflection = (.18+.27*cos(az*5.-1.)+.15*cos(az*9.))*smoothstep(0.,.68,length(back));
  light += blue * (.05 + reflection*.5)*glow(inside,.066);
  light += dispersion(inside-.003,.002)*(.39+reflection);
  light += snow * (.28 + reflection) * (line(inside-.014,.0014)+.34*line(inside-.032,.003));
  light += blue * .42 * line(inside+.011,.004);
  if (inside < 0.) {
    float edge = 1.-length(local.xy-vec2(.13,0.));
    light += snow*(.3+reflection)*(.45*glow(edge,.023)+.35*line(edge,.003));
    light += blue * (.22+.15*cos(az*12.)) * glow(edge+.052,.018);
  }

  // Refraction bends the ray across the two faces, approaching the focal point.
  vec2 q = screen - (T.xy - vec2(.318,-.146)) * (.21 + .38*d);
  float ray = q.y - q.x*.166 + .022*d;
  float strength = .36 + .8*glow(q.x,.18);
  light += blue * strength * (.14 * glow(ray,.18) + .4 * glow(ray,.022));
  light += snow * strength * (.54 * glow(ray,.009) + line(ray,.002));
  light += blue * .22 * glow(ray+.13*q.x,.022);
  light += snow * .68 * glow(length(vec2(q.x,ray)),.024);

  // Edge polish, internal reflection bands and grazing highlights.
  float key = (.5+.5*sin(5.*a+1.1))*rim;
  float strip = (.48 + .45*cos(9.*a-.7))*rim;
  light += blue * (key*.34+.04)*glow(d-.045,.026);
  light += snow * (.12+.52*key) * line(d-.071,.0016);
  light += blue * .2 * line(d-.081,.001);
  light += snow * (.1+strip) * line(d-.036,.002);
  light += vec3(.58,.68,.84)*rim*glow(d-.137,.0015)*key;
  light += vec3(.19,.38,.58)*rim*glow(d-.151,.0013);
  float bevel = smoothstep(.965,.996,r);
  vec3 edge = blue*(.12+.45*key+.08*cos(19.*a)) + snow*(strip+.06)*.42;
  edge += snow * (glow(R.y-.57,.04)+.65*glow(R.z-.14,.046)+glow(R.x+.87,.05));
  edge *= .4 + .37*cos(z*115.+a*2.);
  edge += snow * (.13+strip) * (line(z-.049,.003) + line(z+.042,.002)+.8*line(z+.057,.006));
  edge += blue * .31 * pow(.5+.5*cos(z*530.), 4.);
  edge += snow * 1.4 * glow(N.z,.09);
  light = mix(light, edge, max(side,bevel));
  light += snow * line(d-.022,.002)*(.25+strip);
  light *= 1.-rim*(.32-.32*cos(a*4.-.3));
  light += snow * rim * (glow(a-1.64,.12)+glow(a+1.17,.14)) * .84;
  light += snow * .9 * glow(screen.y-screen.x*.166,.022)*smoothstep(.89,.98,r);

  gl_FragColor = vec4(light, mix(.86,1.,smoothstep(.85,.99,r)));
}
