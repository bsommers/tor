// src/core/css.ts
var STRUCTURAL = /[;{}<>\\\n\r\f]|\/\*/;
var RESOURCE = /\burl\s*\(|\bimage-set\s*\(|\bimage\s*\(|\bexpression\s*\(|@import|javascript:/i;
var QUOTES = /["'`]/;
function isSafeCssValue(v) {
  if (typeof v !== "string") return false;
  return !STRUCTURAL.test(v) && !RESOURCE.test(v) && !QUOTES.test(v);
}
function assertSafeCssValue(v, name) {
  if (typeof v !== "string") {
    throw new TypeError(`[framekit] Unsafe CSS value for "${name}": ${String(v)}`);
  }
  if (!isSafeCssValue(v)) {
    throw new TypeError(
      `[framekit] Unsafe CSS value for "${name}": ${String(v).slice(0, 80)}`
    );
  }
  return v;
}
function hasOwn(obj, key) {
  return Object.prototype.hasOwnProperty.call(obj, key);
}
function stripUndefined(obj) {
  const out = {};
  for (const [k, v] of Object.entries(obj)) {
    if (v !== void 0) out[k] = v;
  }
  return out;
}
function toLength(v, name = "length") {
  if (typeof v === "number") {
    if (!Number.isFinite(v)) {
      throw new TypeError(`[framekit] Unsafe CSS value for "${name}": ${v}`);
    }
    return v === 0 ? "0px" : `${v}px`;
  }
  return assertSafeCssValue(v, name);
}

// src/core/tokens.ts
var radii = {
  none: "0px",
  sm: "4px",
  md: "8px",
  lg: "12px",
  xl: "16px",
  "2xl": "24px",
  full: "9999px"
};
var space = {
  "0": "0px",
  xs: "4px",
  sm: "8px",
  md: "16px",
  lg: "24px",
  xl: "32px",
  "2xl": "48px"
};
function fromScale(scale, value, name = "scale") {
  if (typeof value === "number") return toLength(value, name);
  if (hasOwn(scale, value)) return scale[value];
  return toLength(value, name);
}
function tone(solid, fg, border, extras = {}) {
  return {
    solid,
    contrast: "#FFFFFF",
    fg,
    subtle: "#F8FAFC",
    muted: "#F1F5F9",
    border,
    accent: solid,
    surface: "#FFFFFF",
    ink: "#0F172A",
    ...extras
  };
}
var tones = {
  neutral: tone("#334155", "#334155", "#CBD5E1", {
    accent: "#64748B",
    subtle: "#F8FAFC",
    muted: "#F1F5F9"
  }),
  primary: tone("#2563EB", "#1D4ED8", "#93C5FD"),
  success: tone("#15803D", "#166534", "#86EFAC"),
  warning: tone("#A16207", "#854D0E", "#FDE047"),
  danger: tone("#DC2626", "#B91C1C", "#FCA5A5"),
  info: tone("#0284C7", "#0369A1", "#7DD3FC")
};
var SLOT_KEYS = [
  "solid",
  "contrast",
  "fg",
  "subtle",
  "muted",
  "border",
  "accent",
  "surface",
  "ink"
];
function createTone(solid, overrides = {}) {
  assertSafeCssValue(solid, "solid");
  for (const [k, v] of Object.entries(overrides)) {
    if (v !== void 0) assertSafeCssValue(v, k);
  }
  const base = tone(solid, solid, solid);
  return { ...base, solid, ...overrides };
}
function validateToneSlots(colors, toneName) {
  for (const slot of SLOT_KEYS) {
    assertSafeCssValue(colors[slot], `${toneName}.${slot}`);
  }
}

// src/core/shapes.ts
var R = "var(--fk-radius, 8px)";
var C = "var(--fk-cut, 12px)";
function clip(points) {
  return {
    clipPath: `polygon(${points})`,
    borderRadius: "0px"
  };
}
var ticketMask = [
  `radial-gradient(circle at 0 50%, transparent ${C}, #000 calc(${C} + 0.5px))`,
  `radial-gradient(circle at 100% 50%, transparent ${C}, #000 calc(${C} + 0.5px))`
].join(", ");
var shapes = {
  square: {
    kind: "radius",
    description: "Sharp corners",
    style: { borderRadius: "0px" }
  },
  rounded: {
    kind: "radius",
    description: "Token radius",
    style: { borderRadius: R }
  },
  pill: {
    kind: "radius",
    description: "Capsule",
    style: { borderRadius: "9999px" }
  },
  oval: {
    kind: "radius",
    description: "Elliptical",
    style: { borderRadius: "50%" }
  },
  circle: {
    kind: "radius",
    description: "Circle",
    style: { borderRadius: "50%", aspectRatio: "1 / 1" }
  },
  squircle: {
    kind: "radius",
    description: "Superellipse-ish",
    style: { borderRadius: `calc(${R} * 2.5)`, cornerShape: "squircle" }
  },
  leaf: {
    kind: "radius",
    description: "Organic leaf",
    style: { borderRadius: `calc(${R} * 3) 0px` }
  },
  tab: {
    kind: "radius",
    description: "Top-rounded tab",
    style: { borderRadius: `${R} ${R} 0px 0px` }
  },
  blob: {
    kind: "radius",
    description: "Organic blob",
    style: {
      borderRadius: "30% 70% 70% 30% / 30% 30% 70% 70%"
    }
  },
  ticket: {
    kind: "mask",
    description: "Notched ticket",
    style: {
      borderRadius: R,
      maskImage: ticketMask,
      maskSize: "51% 100%",
      maskPosition: "left center, right center",
      maskRepeat: "no-repeat",
      WebkitMaskImage: ticketMask,
      WebkitMaskSize: "51% 100%",
      WebkitMaskPosition: "left center, right center",
      WebkitMaskRepeat: "no-repeat"
    }
  },
  // Placeholder: the real mask depends on `edges`, so frameStyles overlays
  // puzzleMask(edges) when shape === "puzzle" (see core/puzzle.ts).
  puzzle: {
    kind: "mask",
    description: "Jigsaw piece (edges via puzzleMask)",
    style: { borderRadius: "0px" }
  },
  chamfer: {
    kind: "clip",
    description: "Chamfered corners",
    style: clip(
      `${C} 0, calc(100% - ${C}) 0, 100% ${C}, 100% calc(100% - ${C}), calc(100% - ${C}) 100%, ${C} 100%, 0 calc(100% - ${C}), 0 ${C}`
    )
  },
  notched: {
    kind: "clip",
    description: "Top-right notch",
    style: clip(`0 0, calc(100% - ${C}) 0, 100% ${C}, 100% 100%, 0 100%`)
  },
  hexagon: {
    kind: "clip",
    description: "Hexagon",
    style: clip(
      `${C} 0, calc(100% - ${C}) 0, 100% 50%, calc(100% - ${C}) 100%, ${C} 100%, 0 50%`
    )
  },
  diamond: {
    kind: "clip",
    description: "Diamond (ignores cut)",
    style: clip("50% 0, 100% 50%, 50% 100%, 0 50%")
  },
  parallelogram: {
    kind: "clip",
    description: "Parallelogram",
    style: clip(`${C} 0, 100% 0, calc(100% - ${C}) 100%, 0 100%`)
  },
  chevron: {
    kind: "clip",
    description: "Chevron / breadcrumb",
    style: clip(
      `0 0, calc(100% - ${C}) 0, 100% 50%, calc(100% - ${C}) 100%, 0 100%, ${C} 50%`
    )
  }
};
var shapeNames = Object.keys(shapes);

// src/core/variants.ts
var SHADOW_STACK = "var(--fk-variant-shadow, 0 0 #0000), var(--fk-elevation-shadow, 0 0 #0000)";
var bw = (fallback) => `var(--fk-border-width, ${fallback})`;
var mix = (c, pct, other = "transparent") => `color-mix(in srgb, ${c} ${pct}%, ${other})`;
var HOVER_SHADOW = "0 12px 20px -6px rgba(15,23,42,0.18), 0 4px 8px -4px rgba(15,23,42,0.12)";
var baseFrameStyle = {
  boxSizing: "border-box",
  borderStyle: "solid",
  borderWidth: bw("1px"),
  borderColor: "transparent",
  boxShadow: SHADOW_STACK,
  transitionProperty: "box-shadow, transform, background-color, border-color, color",
  transitionDuration: "160ms",
  transitionTimingFunction: "cubic-bezier(0.2, 0, 0, 1)"
};
var variants = {
  solid: (c) => ({
    backgroundColor: c.solid,
    color: c.contrast,
    borderColor: "transparent"
  }),
  subtle: (c) => ({
    backgroundColor: c.subtle,
    color: c.fg,
    borderColor: "transparent"
  }),
  surface: (c) => ({
    backgroundColor: c.subtle,
    color: c.fg,
    borderColor: c.border,
    borderWidth: bw("1px")
  }),
  outline: (c) => ({
    backgroundColor: "transparent",
    color: c.fg,
    borderColor: c.border,
    borderWidth: bw("1px")
  }),
  dashed: (c) => ({
    backgroundColor: "transparent",
    color: c.fg,
    borderColor: c.border,
    borderStyle: "dashed",
    borderWidth: bw("2px")
  }),
  dotted: (c) => ({
    backgroundColor: "transparent",
    color: c.fg,
    borderColor: c.border,
    borderStyle: "dotted",
    borderWidth: bw("3px")
  }),
  double: (c) => ({
    backgroundColor: "transparent",
    color: c.fg,
    borderColor: c.border,
    borderStyle: "double",
    borderWidth: bw("4px")
  }),
  ghost: (c) => ({
    backgroundColor: "transparent",
    color: c.fg,
    borderColor: "transparent"
  }),
  elevated: (c) => ({
    backgroundColor: c.surface,
    color: c.ink,
    borderColor: mix(c.border, 45),
    "--fk-variant-shadow": `0 1px 3px ${sh(0.14)}`
  }),
  inset: (c) => ({
    backgroundColor: c.muted,
    color: c.fg,
    borderColor: "transparent",
    "--fk-variant-shadow": `inset 0 2px 6px ${mix(c.ink, 10)}`
  }),
  glass: (c) => ({
    backgroundColor: mix(c.surface, 18),
    color: "inherit",
    borderColor: mix(c.surface, 45),
    backdropFilter: "blur(8px)",
    WebkitBackdropFilter: "blur(8px)",
    "--fk-variant-shadow": `0 8px 32px ${mix(c.ink, 18)}`
  }),
  gradient: (c) => ({
    backgroundColor: c.solid,
    color: c.contrast,
    borderColor: "transparent",
    backgroundImage: `linear-gradient(135deg, ${c.solid}, ${c.accent})`
  }),
  gradientBorder: (c) => ({
    backgroundColor: "transparent",
    color: c.ink,
    borderColor: "transparent",
    borderWidth: bw("2px"),
    borderStyle: "solid",
    backgroundImage: `linear-gradient(${c.surface}, ${c.surface}), linear-gradient(135deg, ${c.solid}, ${c.accent})`,
    backgroundOrigin: "border-box",
    backgroundClip: "padding-box, border-box"
  }),
  brutal: (c) => ({
    backgroundColor: c.subtle,
    color: c.ink,
    borderColor: c.ink,
    borderWidth: bw("2px"),
    "--fk-variant-shadow": `4px 4px 0 0 ${c.ink}`
  }),
  neumorphic: (c) => ({
    backgroundColor: c.muted,
    color: c.fg,
    borderColor: "transparent",
    "--fk-variant-shadow": `8px 8px 16px ${mix(c.ink, 12)}, -8px -8px 16px ${mix(c.surface, 80)}`
  })
};
var variantNames = Object.keys(variants);
var sh = (a) => `rgb(var(--fk-shadow-rgb, 15 23 42) / calc(${a} * var(--fk-shadow-k, 1)))`;
var hl = (a) => `inset 0 1px 0 0 rgb(255 255 255 / calc(${a} * var(--fk-shadow-hl, 0)))`;
var gl = (blur) => `0 0 ${blur}px 0 var(--fk-shadow-glow, transparent)`;
var el = (v) => ({ "--fk-elevation-shadow": v });
var elevations = {
  none: (_c) => el("0 0 #0000"),
  xs: (_c) => el(`0 1px 2px 0 ${sh(0.1)}, ${hl(0.04)}`),
  sm: (_c) => el(`0 2px 4px -1px ${sh(0.16)}, 0 1px 2px -1px ${sh(0.12)}, ${hl(0.07)}`),
  md: (_c) => el(
    `0 6px 10px -2px ${sh(0.2)}, 0 3px 5px -3px ${sh(0.16)}, ${hl(0.1)}, ${gl(8)}`
  ),
  lg: (_c) => el(
    `0 14px 22px -4px ${sh(0.24)}, 0 6px 10px -4px ${sh(0.18)}, ${hl(0.14)}, ${gl(14)}`
  ),
  xl: (_c) => el(
    `0 24px 36px -6px ${sh(0.28)}, 0 10px 16px -6px ${sh(0.2)}, ${hl(0.18)}, ${gl(22)}`
  ),
  "2xl": (_c) => el(
    `0 40px 64px -10px ${sh(0.34)}, 0 18px 28px -8px ${sh(0.24)}, ${hl(0.24)}, ${gl(34)}`
  ),
  inner: (_c) => el(`inset 0 3px 6px 0 ${sh(0.22)}, inset 0 0 0 1px ${sh(0.08)}`),
  glow: (c) => el(
    `0 0 0 1px ${mix(c.solid, 35)}, 0 0 24px 2px ${mix(c.solid, 45)}`
  )
};
var elevationNames = Object.keys(elevations);

// src/core/puzzle.ts
var puzzleEdgeKinds = ["tab", "blank", "flat"];
var EDGE_ALLOW = {
  tab: true,
  blank: true,
  flat: true
};
var ALL_FLAT = ["flat", "flat", "flat", "flat"];
function normaliseEdge(v) {
  if (typeof v === "string" && hasOwn(EDGE_ALLOW, v)) {
    return v;
  }
  return "flat";
}
function normalisePuzzleEdges(edges) {
  if (!Array.isArray(edges)) return [...ALL_FLAT];
  return [
    normaliseEdge(edges[0]),
    normaliseEdge(edges[1]),
    normaliseEdge(edges[2]),
    normaliseEdge(edges[3])
  ];
}
var PUZZLE_INSET = 0.19;
var TAB = [
  { k: "L", to: [0.36, 0] },
  { k: "C", c1: [0.43, 5e-3], c2: [0.46, 0.035], to: [0.44, 0.085] },
  { k: "C", c1: [0.425, 0.13], c2: [0.355, 0.15], to: [0.355, 0.205] },
  { k: "C", c1: [0.355, 0.265], c2: [0.425, 0.295], to: [0.5, 0.295] },
  { k: "C", c1: [0.58, 0.295], c2: [0.65, 0.255], to: [0.645, 0.2] },
  { k: "C", c1: [0.64, 0.15], c2: [0.585, 0.13], to: [0.565, 0.085] },
  { k: "C", c1: [0.545, 0.035], c2: [0.57, 5e-3], to: [0.64, 0] },
  { k: "L", to: [1, 0] }
];
function fmt(n) {
  const v = Math.round(n * 1e4) / 1e4;
  return String(Object.is(v, -0) ? 0 : v);
}
function reverseSegs(start, segs) {
  const froms = [];
  let from = start;
  for (const s of segs) {
    froms.push(from);
    from = s.to;
  }
  const out = [];
  for (let i = segs.length - 1; i >= 0; i--) {
    const s = segs[i];
    out.push(
      s.k === "L" ? { k: "L", to: froms[i] } : { k: "C", c1: s.c2, c2: s.c1, to: froms[i] }
    );
  }
  return out;
}
function puzzlePiecePath(edges) {
  const e = normalisePuzzleEdges(edges);
  const I = PUZZLE_INSET;
  const L = 1 - 2 * I;
  const map = [
    (u, v) => [I + u * L, I - v * L],
    // top (left->right)
    (u, v) => [1 - I + v * L, I + u * L],
    // right (top->bottom)
    (u, v) => [I + u * L, 1 - I + v * L],
    // bottom (physical left->right)
    (u, v) => [I - v * L, I + u * L]
    // left (physical top->bottom)
  ];
  const side = (i, kind) => {
    const sign = kind === "tab" ? 1 : -1;
    let segs = kind === "flat" ? [{ k: "L", to: [1, 0] }] : TAB.map(
      (s) => s.k === "L" ? { k: "L", to: [s.to[0], s.to[1] * sign] } : {
        k: "C",
        c1: [s.c1[0], s.c1[1] * sign],
        c2: [s.c2[0], s.c2[1] * sign],
        to: [s.to[0], s.to[1] * sign]
      }
    );
    if (i >= 2) segs = reverseSegs([0, 0], segs).map((s) => s);
    const tr = (p) => map[i](p[0], p[1]);
    return segs.map((s) => {
      const t = tr(s.to);
      if (s.k === "L") return `L${fmt(t[0])} ${fmt(t[1])}`;
      const a = tr(s.c1);
      const b = tr(s.c2);
      return `C${fmt(a[0])} ${fmt(a[1])} ${fmt(b[0])} ${fmt(b[1])} ${fmt(t[0])} ${fmt(t[1])}`;
    }).join("");
  };
  return `M${fmt(I)} ${fmt(I)}${side(0, e[0])}${side(1, e[1])}${side(2, e[2])}${side(3, e[3])}Z`;
}
var KNOB_U = [0.355, 0.65];
var KNOB_V = 0.295;
var LABEL_PAD = 0.03;
function puzzleContentInsets(edges) {
  const e = normalisePuzzleEdges(edges);
  const I = PUZZLE_INSET;
  const L = 1 - 2 * I;
  const flat = I + LABEL_PAD;
  const deep = I + KNOB_V * L + LABEL_PAD;
  const aboveKnobs = 1 - (I + KNOB_U[0] * L - LABEL_PAD);
  const belowKnobs = I + KNOB_U[1] * L + LABEL_PAD;
  const r4 = (n) => Math.round(n * 1e4) / 1e4;
  const ins = e.map((k) => k === "blank" ? deep : flat);
  let best = ins;
  const width = (b) => 1 - b[1] - b[3];
  if (e[1] === "blank" || e[3] === "blank") {
    if (e[0] !== "blank") {
      const top = [flat, flat, aboveKnobs, flat];
      if (width(top) > width(best)) best = top;
    }
    if (e[2] !== "blank") {
      const bottom = [belowKnobs, flat, flat, flat];
      if (width(bottom) > width(best)) best = bottom;
    }
  }
  return [r4(best[0]), r4(best[1]), r4(best[2]), r4(best[3])];
}
function puzzleMask(edges) {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1" preserveAspectRatio="none"><path d="${puzzlePiecePath(edges)}"/></svg>`;
  const image = `url(data:image/svg+xml,${encodeURIComponent(svg)})`;
  return {
    maskImage: image,
    maskSize: "100% 100%",
    maskPosition: "0 0",
    maskRepeat: "no-repeat",
    WebkitMaskImage: image,
    WebkitMaskSize: "100% 100%",
    WebkitMaskPosition: "0 0",
    WebkitMaskRepeat: "no-repeat"
  };
}
function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a = a + 1831565813 >>> 0;
    let t = a;
    t = Math.imul(t ^ t >>> 15, t | 1);
    t ^= t + Math.imul(t ^ t >>> 7, t | 61);
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
}
function puzzleBoardEdges(rows, cols, seed) {
  const clamp = (n) => Number.isFinite(n) ? Math.max(0, Math.min(64, Math.floor(n))) : 0;
  const R2 = clamp(rows);
  const C2 = clamp(cols);
  const rnd = seed === void 0 || !Number.isFinite(seed) ? null : mulberry32(seed);
  const pick = (r, c, salt) => rnd ? rnd() < 0.5 : (r + c + salt) % 2 === 0;
  const flip = (k) => k === "tab" ? "blank" : k === "blank" ? "tab" : "flat";
  const right = [];
  const down = [];
  for (let r = 0; r < R2; r++) {
    right.push([]);
    down.push([]);
    for (let c = 0; c < C2; c++) {
      right[r].push(c < C2 - 1 ? pick(r, c, 0) ? "tab" : "blank" : "flat");
      down[r].push(r < R2 - 1 ? pick(r, c, 1) ? "blank" : "tab" : "flat");
    }
  }
  const out = [];
  for (let r = 0; r < R2; r++) {
    out.push([]);
    for (let c = 0; c < C2; c++) {
      out[r].push([
        r === 0 ? "flat" : flip(down[r - 1][c]),
        right[r][c],
        down[r][c],
        c === 0 ? "flat" : flip(right[r][c - 1])
      ]);
    }
  }
  return out;
}

// src/core/frame.ts
var frameDefaults = {
  shape: "rounded",
  variant: "outline",
  tone: "neutral",
  elevation: "none",
  radius: "md",
  padding: "md"
};
var validatedPalettes = /* @__PURE__ */ new WeakSet();
var warnedTones = /* @__PURE__ */ new Set();
function isProd() {
  try {
    const env = globalThis.process?.env;
    return env?.NODE_ENV === "production";
  } catch {
    return false;
  }
}
function resolveTone(tone2, palette = tones) {
  const name = tone2 ?? "neutral";
  let colors;
  if (hasOwn(palette, name)) colors = palette[name];
  else if (hasOwn(tones, name)) colors = tones[name];
  if (colors) {
    if (!validatedPalettes.has(colors)) {
      validateToneSlots(colors, name);
      validatedPalettes.add(colors);
    }
    return colors;
  }
  if (!isProd() && !warnedTones.has(name)) {
    warnedTones.add(name);
    console.warn(
      `[framekit] Unknown tone "${name}", falling back to "neutral".`
    );
  }
  return tones.neutral;
}
function resolveNamed(map, name, fallback) {
  if (name && hasOwn(map, name)) return name;
  return fallback;
}
function frameStyles(options = {}, palette) {
  const o = {
    ...frameDefaults,
    ...stripUndefined(options)
  };
  const colors = resolveTone(o.tone, palette ?? tones);
  const shapeName = resolveNamed(shapes, o.shape, "rounded");
  const variantName = resolveNamed(variants, o.variant, "outline");
  const elevationName = resolveNamed(elevations, o.elevation, "none");
  const shape = shapes[shapeName];
  const variantStyle = variants[variantName](colors);
  const elevationStyle = elevations[elevationName](colors);
  const style = {
    ...baseFrameStyle,
    ...variantStyle,
    ...shape.style,
    ...shapeName === "puzzle" ? puzzleMask(o.edges) : {},
    ...elevationStyle,
    "--fk-radius": fromScale(radii, o.radius ?? "md", "radius"),
    "--fk-focus-ring": colors.solid,
    padding: fromScale(space, o.padding ?? "md", "padding")
  };
  if (o.cut != null) style["--fk-cut"] = toLength(o.cut, "cut");
  if (o.borderWidth != null) {
    style["--fk-border-width"] = toLength(o.borderWidth, "borderWidth");
  }
  if (o.interactive) {
    style["--fk-hover-shadow"] = HOVER_SHADOW;
    style.cursor = "pointer";
  }
  return style;
}
function frameClassName(opts) {
  const shape = resolveNamed(shapes, opts.shape, "rounded");
  const variant = resolveNamed(variants, opts.variant, "outline");
  const parts = [
    "fk-frame",
    `fk-shape-${shape}`,
    `fk-variant-${variant}`
  ];
  if (opts.interactive) parts.push("fk-interactive");
  return parts.join(" ");
}
var UNITLESS = /* @__PURE__ */ new Set([
  "animationIterationCount",
  "aspectRatio",
  "borderImageSlice",
  "columnCount",
  "columns",
  "flex",
  "flexGrow",
  "flexShrink",
  "fontWeight",
  "gridArea",
  "gridColumn",
  "gridColumnEnd",
  "gridColumnStart",
  "gridRow",
  "gridRowEnd",
  "gridRowStart",
  "lineHeight",
  "opacity",
  "order",
  "orphans",
  "tabSize",
  "widows",
  "zIndex",
  "zoom"
]);
var PROP_NAME = /^(--[A-Za-z0-9_-]+|[A-Za-z][A-Za-z0-9]*)$/;
var UNSAFE_VALUE = /[;{}<>\\\n\r\f]|\/\*/;
function toKebab(prop) {
  if (prop.startsWith("--")) return prop;
  return prop.replace(/^Webkit/, "-webkit").replace(/^Moz/, "-moz").replace(/^ms/, "-ms").replace(/([A-Z])/g, "-$1").toLowerCase();
}
function toUnitStyle(style) {
  const out = {};
  for (const [prop, v] of Object.entries(style)) {
    if (v === void 0) continue;
    out[prop] = typeof v === "number" && v !== 0 && !prop.startsWith("--") && !UNITLESS.has(prop) ? `${v}px` : v;
  }
  return out;
}
function toCssText(style) {
  const parts = [];
  for (const [prop, raw] of Object.entries(style)) {
    if (raw === null || raw === void 0 || raw === "") continue;
    if (!PROP_NAME.test(prop)) {
      throw new TypeError(`[framekit] Invalid CSS property name: ${prop}`);
    }
    let value;
    if (typeof raw === "number") {
      if (!Number.isFinite(raw)) {
        throw new TypeError(`[framekit] Unsafe CSS value for "${prop}": ${raw}`);
      }
      value = raw === 0 || prop.startsWith("--") || UNITLESS.has(prop) ? String(raw) : `${raw}px`;
    } else {
      value = String(raw);
      if (UNSAFE_VALUE.test(value)) {
        throw new TypeError(
          `[framekit] Unsafe CSS value for "${prop}": ${value.slice(0, 80)}`
        );
      }
    }
    parts.push(`${toKebab(prop)}: ${value};`);
  }
  return parts.join(" ");
}

// src/core/divider.ts
var dividerVariants = [
  "solid",
  "dashed",
  "dotted",
  "double",
  "gradient",
  "fade"
];
function dividerLineStyles(opts = {}, palette) {
  return dividerLineStylesFromColors(
    opts,
    resolveTone(opts.tone ?? "neutral", palette)
  );
}
function dividerLineStylesFromColors(opts, c) {
  const variant = opts.variant ?? "solid";
  const orientation = opts.orientation ?? "horizontal";
  const t = toLength(
    opts.thickness ?? (variant === "double" ? 3 : 1),
    "thickness"
  );
  const base = orientation === "vertical" ? {
    alignSelf: "stretch",
    width: "auto",
    minHeight: "1em",
    flexShrink: 0
  } : {
    width: "100%",
    height: "auto",
    flexGrow: 1
  };
  if (variant === "gradient" || variant === "fade") {
    const dir = orientation === "vertical" ? "to bottom" : "to right";
    const image = variant === "gradient" ? `linear-gradient(${dir}, ${c.solid}, ${c.accent})` : `linear-gradient(${dir}, transparent, ${c.border}, transparent)`;
    return {
      ...base,
      border: 0,
      backgroundImage: image,
      ...orientation === "vertical" ? { width: t } : { height: t }
    };
  }
  const borderSide = orientation === "vertical" ? { borderLeft: `${t} ${variant} ${c.border}` } : { borderTop: `${t} ${variant} ${c.border}` };
  return {
    ...base,
    border: 0,
    ...borderSide
  };
}
function dividerLabelledStyles(orientation = "horizontal") {
  return orientation === "vertical" ? {
    display: "flex",
    flexDirection: "column",
    alignItems: "center",
    gap: 8,
    alignSelf: "stretch"
  } : {
    display: "flex",
    alignItems: "center",
    gap: 12,
    width: "100%"
  };
}
var dividerLabelStyle = {
  fontSize: "0.8125em",
  fontWeight: 500,
  whiteSpace: "nowrap",
  opacity: 0.75
};

// src/core/themes.ts
function parseHex(hex) {
  const h = hex.replace("#", "");
  const f = h.length === 3 ? h.replace(/./g, (c) => c + c) : h;
  return [0, 2, 4].map((i) => parseInt(f.slice(i, i + 2), 16));
}
function mixHex(a, b, t) {
  const ca = parseHex(a);
  const cb = parseHex(b);
  const out = ca.map((v, i) => Math.round(v * t + cb[i] * (1 - t)));
  return "#" + out.map((v) => v.toString(16).padStart(2, "0")).join("").toUpperCase();
}
function lum(hex) {
  const f = (c) => {
    const x = c / 255;
    return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
  };
  const [r, g, b] = parseHex(hex);
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}
function ratio(a, b) {
  const x = lum(a);
  const y = lum(b);
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}
function toneKit(ctx) {
  return (solid, fg, border, overrides = {}) => {
    const contrast = [ctx.canvas, "#FFFFFF", ctx.ink].reduce(
      (best, c) => ratio(c, solid) > ratio(best, solid) ? c : best
    );
    return {
      solid,
      contrast,
      fg,
      subtle: mixHex(solid, ctx.surface, 0.07),
      muted: mixHex(solid, ctx.surface, 0.14),
      border,
      accent: fg,
      surface: ctx.surface,
      ink: ctx.ink,
      ...overrides
    };
  };
}
var plex = {
  sans: '"IBM Plex Sans", "Segoe UI", system-ui, sans-serif',
  mono: '"IBM Plex Mono", ui-monospace, Menlo, Consolas, monospace'
};
var fira = {
  sans: '"Fira Code", ui-monospace, Menlo, monospace',
  mono: '"Fira Code", ui-monospace, Menlo, monospace'
};
var t_gis = toneKit({ canvas: "#FAFAF8", surface: "#FFFFFF", ink: "#201E20" });
var gisTheme = {
  name: "gis",
  label: "// GIS",
  hint: "warm light terracotta",
  source: "public sample brand theme for framekit demos",
  canvas: "#FAFAF8",
  panel: "#FFFFFF",
  ink: "#201E20",
  mutedText: "#766D66",
  fonts: {
    sans: '"Arial Nova", Arial, "Helvetica Neue", Helvetica, sans-serif',
    mono: '"SF Mono", Menlo, Consolas, monospace',
    display: '"Fraunces", Georgia, serif'
  },
  radii: { sm: "4px", md: "8px", card: "12px", pill: "9999px" },
  defaults: { tone: "neutral" },
  colorScheme: "light",
  effects: {
    glow: "none",
    scanlines: "none",
    grid: "none"
  },
  elevation: {
    flat: "0 1px 2px rgba(32, 30, 32, 0.08)",
    raised: "0 2px 8px rgba(32, 30, 32, 0.10)",
    overlay: "0 12px 32px rgba(32, 30, 32, 0.18)"
  },
  motion: { fast: "120ms", base: "180ms", easing: "cubic-bezier(0.2, 0, 0, 1)" },
  tones: {
    neutral: t_gis("#201E20", "#201E20", "#766D66", {
      accent: "#766D66"
    }),
    primary: t_gis("#8E4F2E", "#8E4F2E", "#A8613A"),
    success: t_gis("#437151", "#437151", "#437151"),
    warning: t_gis("#7F5A00", "#7F5A00", "#7F5A00"),
    danger: t_gis("#B54242", "#B54242", "#B54242"),
    info: t_gis("#3F6399", "#3F6399", "#3F6399"),
    alt: t_gis("#725AA8", "#725AA8", "#725AA8")
  }
};
var t_grid = toneKit({ canvas: "#050813", surface: "#0A1024", ink: "#E2F1F8" });
var gridTheme = {
  name: "grid",
  label: "// GRID",
  hint: "TRON cyan / pink",
  source: "example \u2014 TRON grid",
  canvas: "#050813",
  panel: "#0A1024",
  ink: "#E2F1F8",
  mutedText: "#8CA3BF",
  fonts: { ...fira, display: '"Orbitron", "Fira Code", sans-serif' },
  radii: { sm: "2px", md: "4px", card: "8px", pill: "9999px" },
  defaults: { tone: "primary" },
  colorScheme: "dark",
  effects: {
    glow: "0 0 14px rgba(0, 240, 255, 0.45)",
    scanlines: "repeating-linear-gradient(0deg, rgba(0, 240, 255, 0.05) 0px, rgba(0, 240, 255, 0.05) 1px, transparent 1px, transparent 3px)",
    grid: "linear-gradient(rgba(0, 240, 255, 0.08) 1px, transparent 1px), linear-gradient(90deg, rgba(0, 240, 255, 0.08) 1px, transparent 1px)"
  },
  elevation: {
    flat: "none",
    raised: "0 0 0 1px rgba(0, 240, 255, 0.35)",
    overlay: "0 0 24px rgba(0, 240, 255, 0.35)"
  },
  motion: { fast: "90ms", base: "180ms", easing: "cubic-bezier(0.2, 0, 0, 1)" },
  tones: {
    neutral: t_grid("#8CA3BF", "#C5D4E4", "#8CA3BF"),
    primary: t_grid("#00F0FF", "#00F0FF", "#00F0FF"),
    success: t_grid("#00FF9D", "#00FF9D", "#00FF9D"),
    warning: t_grid("#FFB703", "#FFB703", "#FFB703"),
    danger: t_grid("#FF007F", "#FF4DA6", "#FF007F"),
    info: t_grid("#38BDF8", "#38BDF8", "#38BDF8"),
    alt: t_grid("#FF4DA6", "#FF4DA6", "#FF007F")
  }
};
var t_neon = toneKit({ canvas: "#050811", surface: "#0B1428", ink: "#F0F6FC" });
var neonTheme = {
  name: "neon",
  label: "// NEON",
  hint: "Pages cyan HUD",
  source: "example \u2014 Pages cyan HUD",
  canvas: "#050811",
  panel: "#0B1428",
  ink: "#F0F6FC",
  mutedText: "#94A3B8",
  fonts: { ...plex, display: '"Orbitron", "IBM Plex Sans", sans-serif' },
  radii: { sm: "4px", md: "8px", card: "12px", pill: "9999px" },
  defaults: { tone: "primary" },
  colorScheme: "dark",
  effects: {
    glow: "0 0 12px rgba(0, 229, 255, 0.4)",
    scanlines: "none",
    grid: "none"
  },
  elevation: {
    flat: "none",
    raised: "0 4px 16px rgba(0, 0, 0, 0.45)",
    overlay: "0 0 28px rgba(0, 229, 255, 0.3)"
  },
  motion: { fast: "120ms", base: "180ms", easing: "cubic-bezier(0.2, 0, 0, 1)" },
  tones: {
    neutral: t_neon("#94A3B8", "#CBD5E1", "#94A3B8"),
    primary: t_neon("#00E5FF", "#00E5FF", "#00E5FF"),
    success: t_neon("#00FF9D", "#00FF9D", "#00FF9D"),
    warning: t_neon("#FFB703", "#FFB703", "#FFB703"),
    danger: t_neon("#FF5C9A", "#FF5C9A", "#FF2A85"),
    info: t_neon("#38BDF8", "#38BDF8", "#38BDF8"),
    alt: t_neon("#C4B5FD", "#C4B5FD", "#A78BFA")
  }
};
var t_terminal = toneKit({ canvas: "#0A0C08", surface: "#10140A", ink: "#FFE9A8" });
var terminalTheme = {
  name: "terminal",
  label: "// 3270",
  hint: "amber phosphor",
  source: "example \u2014 amber phosphor terminal",
  canvas: "#0A0C08",
  panel: "#10140A",
  ink: "#FFE9A8",
  mutedText: "#A88B3D",
  fonts: {
    sans: plex.mono,
    mono: plex.mono,
    display: '"IBM Plex Mono", ui-monospace, Menlo, monospace'
  },
  radii: { sm: "0px", md: "2px", card: "4px", pill: "9999px" },
  defaults: { tone: "primary" },
  colorScheme: "dark",
  effects: {
    glow: "0 0 8px rgba(255, 176, 0, 0.5)",
    scanlines: "repeating-linear-gradient(0deg, rgba(255, 176, 0, 0.06) 0px, rgba(255, 176, 0, 0.06) 1px, transparent 1px, transparent 3px)",
    grid: "none"
  },
  elevation: {
    flat: "none",
    raised: "0 0 0 1px rgba(255, 176, 0, 0.35)",
    overlay: "0 0 0 2px rgba(255, 176, 0, 0.6)"
  },
  motion: { fast: "90ms", base: "120ms", easing: "steps(4, end)" },
  tones: {
    neutral: t_terminal("#A88B3D", "#FFE9A8", "#A88B3D"),
    primary: t_terminal("#FFB000", "#FFB000", "#FFB000"),
    success: t_terminal("#C8FF00", "#C8FF00", "#C8FF00"),
    warning: t_terminal("#FFCC33", "#FFCC33", "#FFCC33"),
    danger: t_terminal("#FF8A33", "#FF8A33", "#FF6A00"),
    info: t_terminal("#FFF1B8", "#FFF1B8", "#FFF1B8"),
    alt: t_terminal("#FF8C33", "#FF8C33", "#FF6A00")
  }
};
var t_harbor = toneKit({ canvas: "#071318", surface: "#0C1C24", ink: "#D7F0EA" });
var harborTheme = {
  name: "harbor",
  label: "// HARBOR",
  hint: "navy / seafoam",
  source: "example \u2014 maritime navy / seafoam",
  canvas: "#071318",
  panel: "#0C1C24",
  ink: "#D7F0EA",
  mutedText: "#7AA8A0",
  fonts: { ...plex, display: '"Orbitron", "IBM Plex Sans", sans-serif' },
  radii: { sm: "4px", md: "8px", card: "10px", pill: "9999px" },
  defaults: { tone: "primary" },
  colorScheme: "dark",
  effects: {
    glow: "0 0 10px rgba(46, 196, 182, 0.35)",
    scanlines: "none",
    grid: "none"
  },
  elevation: {
    flat: "none",
    raised: "0 4px 14px rgba(0, 0, 0, 0.4)",
    overlay: "0 12px 32px rgba(0, 0, 0, 0.55)"
  },
  motion: { fast: "120ms", base: "180ms", easing: "cubic-bezier(0.2, 0, 0, 1)" },
  tones: {
    neutral: t_harbor("#7AA8A0", "#B8D9D3", "#7AA8A0"),
    primary: t_harbor("#2EC4B6", "#2EC4B6", "#2EC4B6"),
    success: t_harbor("#3DDC97", "#3DDC97", "#3DDC97"),
    warning: t_harbor("#E9C46A", "#E9C46A", "#E9C46A"),
    danger: t_harbor("#FF8A6A", "#FF8A6A", "#E76F51"),
    info: t_harbor("#4CC9F0", "#4CC9F0", "#4CC9F0"),
    alt: t_harbor("#48B5C4", "#48B5C4", "#48B5C4")
  }
};
var t_ember = toneKit({ canvas: "#140E0C", surface: "#1C1410", ink: "#F3E6D8" });
var emberTheme = {
  name: "ember",
  label: "// EMBER",
  hint: "charcoal / copper",
  source: "example \u2014 industrial charcoal / copper",
  canvas: "#140E0C",
  panel: "#1C1410",
  ink: "#F3E6D8",
  mutedText: "#B08968",
  fonts: { ...plex, display: '"IBM Plex Sans", "Segoe UI", system-ui, sans-serif' },
  radii: { sm: "3px", md: "6px", card: "6px", pill: "9999px" },
  defaults: { tone: "primary" },
  colorScheme: "dark",
  effects: {
    glow: "0 0 10px rgba(232, 146, 74, 0.35)",
    scanlines: "none",
    grid: "none"
  },
  elevation: {
    flat: "none",
    raised: "0 3px 10px rgba(0, 0, 0, 0.45)",
    overlay: "0 12px 28px rgba(0, 0, 0, 0.6)"
  },
  motion: { fast: "120ms", base: "180ms", easing: "cubic-bezier(0.2, 0, 0, 1)" },
  tones: {
    neutral: t_ember("#B08968", "#E8D0B8", "#B08968"),
    primary: t_ember("#E8924A", "#E8924A", "#D9773A"),
    success: t_ember("#A8D07A", "#A8D07A", "#8FBF6A"),
    warning: t_ember("#F0C050", "#F0C050", "#E8A838"),
    danger: t_ember("#FF7A5C", "#FF7A5C", "#E85A3C"),
    info: t_ember("#E0A078", "#E0A078", "#C7754C"),
    alt: t_ember("#D4A078", "#D4A078", "#A15E3D")
  }
};
var t_glacier = toneKit({ canvas: "#F2F6FA", surface: "#FFFFFF", ink: "#1A2B3C" });
var glacierTheme = {
  name: "glacier",
  label: "// GLACIER",
  hint: "ice / steel blue",
  source: "example \u2014 arctic ice / steel blue",
  canvas: "#F2F6FA",
  panel: "#FFFFFF",
  ink: "#1A2B3C",
  mutedText: "#5A7188",
  fonts: { ...plex, display: '"IBM Plex Sans", "Segoe UI", system-ui, sans-serif' },
  radii: { sm: "6px", md: "10px", card: "14px", pill: "9999px" },
  defaults: { tone: "primary" },
  colorScheme: "light",
  effects: {
    glow: "none",
    scanlines: "none",
    grid: "none"
  },
  elevation: {
    flat: "0 1px 2px rgba(26, 43, 60, 0.08)",
    raised: "0 3px 10px rgba(26, 43, 60, 0.12)",
    overlay: "0 12px 32px rgba(26, 43, 60, 0.20)"
  },
  motion: { fast: "120ms", base: "180ms", easing: "cubic-bezier(0.2, 0, 0, 1)" },
  tones: {
    neutral: t_glacier("#1A2B3C", "#1A2B3C", "#5A7188", {
      accent: "#5A7188"
    }),
    primary: t_glacier("#1E5A96", "#1E5A96", "#2B6CB0"),
    success: t_glacier("#246B58", "#246B58", "#2F6F5E"),
    warning: t_glacier("#8A5F10", "#8A5F10", "#9A6B16"),
    danger: t_glacier("#9E3030", "#9E3030", "#B03A3A"),
    info: t_glacier("#2F6A8F", "#2F6A8F", "#3A7CA5"),
    alt: t_glacier("#3A5F94", "#3A5F94", "#3F6399")
  }
};
var t_meadow = toneKit({ canvas: "#F4F7F2", surface: "#FFFFFF", ink: "#1E2A1E" });
var meadowTheme = {
  name: "meadow",
  label: "// MEADOW",
  hint: "sage / moss",
  source: "example \u2014 sage field / moss",
  canvas: "#F4F7F2",
  panel: "#FFFFFF",
  ink: "#1E2A1E",
  mutedText: "#5C6B5A",
  fonts: { ...plex, display: '"Fraunces", Georgia, serif' },
  radii: { sm: "8px", md: "12px", card: "16px", pill: "9999px" },
  defaults: { tone: "primary" },
  colorScheme: "light",
  effects: {
    glow: "none",
    scanlines: "none",
    grid: "none"
  },
  elevation: {
    flat: "0 1px 2px rgba(30, 42, 30, 0.08)",
    raised: "0 3px 10px rgba(30, 42, 30, 0.12)",
    overlay: "0 12px 32px rgba(30, 42, 30, 0.20)"
  },
  motion: { fast: "120ms", base: "180ms", easing: "cubic-bezier(0.2, 0, 0, 1)" },
  tones: {
    neutral: t_meadow("#1E2A1E", "#1E2A1E", "#5C6B5A", {
      accent: "#5C6B5A"
    }),
    primary: t_meadow("#3E6A3D", "#3E6A3D", "#4F7A4E"),
    success: t_meadow("#2F6A3C", "#2F6A3C", "#3D7A4A"),
    warning: t_meadow("#7A5E18", "#7A5E18", "#8A6B20"),
    danger: t_meadow("#8F3630", "#8F3630", "#A3443A"),
    info: t_meadow("#2E6A78", "#2E6A78", "#3E7A88"),
    alt: t_meadow("#5A6A3A", "#5A6A3A", "#6B7A4E")
  }
};
var t_volt = toneKit({ canvas: "#060806", surface: "#0C100C", ink: "#E8FFE0" });
var voltTheme = {
  name: "volt",
  label: "// VOLT",
  hint: "electric lime",
  source: "example \u2014 high-contrast electric lime",
  canvas: "#060806",
  panel: "#0C100C",
  ink: "#E8FFE0",
  mutedText: "#7A9A6A",
  fonts: { ...fira, display: '"Fira Code", ui-monospace, Menlo, monospace' },
  radii: { sm: "1px", md: "2px", card: "2px", pill: "9999px" },
  defaults: { tone: "primary" },
  colorScheme: "dark",
  effects: {
    glow: "0 0 12px rgba(184, 255, 0, 0.4)",
    scanlines: "none",
    grid: "linear-gradient(rgba(184, 255, 0, 0.05) 1px, transparent 1px), linear-gradient(90deg, rgba(184, 255, 0, 0.05) 1px, transparent 1px)"
  },
  elevation: {
    flat: "none",
    raised: "0 0 0 1px rgba(184, 255, 0, 0.3)",
    overlay: "0 0 24px rgba(184, 255, 0, 0.3)"
  },
  motion: { fast: "90ms", base: "180ms", easing: "cubic-bezier(0.2, 0, 0, 1)" },
  tones: {
    neutral: t_volt("#7A9A6A", "#C8E0B8", "#7A9A6A"),
    primary: t_volt("#B8FF00", "#B8FF00", "#B8FF00"),
    success: t_volt("#00FF88", "#00FF88", "#00FF88"),
    warning: t_volt("#E8FF00", "#E8FF00", "#E8FF00"),
    danger: t_volt("#FF6A80", "#FF6A80", "#FF3D5A"),
    info: t_volt("#7DFFB0", "#7DFFB0", "#7DFFB0"),
    alt: t_volt("#C8FF40", "#C8FF40", "#88CC00")
  }
};
var themes = {
  gis: gisTheme,
  grid: gridTheme,
  neon: neonTheme,
  terminal: terminalTheme,
  harbor: harborTheme,
  ember: emberTheme,
  glacier: glacierTheme,
  meadow: meadowTheme,
  volt: voltTheme
};
var themeNames = Object.keys(themes);
function getTheme(name) {
  if (hasOwn(themes, name)) return themes[name];
  return gisTheme;
}
var lightThemeNames = themeNames.filter(
  (n) => themes[n].colorScheme === "light"
);
var darkThemeNames = themeNames.filter(
  (n) => themes[n].colorScheme === "dark"
);
function isLightTheme(name) {
  return hasOwn(themes, name) && themes[name].colorScheme === "light";
}
var themeSkins = themeNames.map((id) => ({
  id,
  label: themes[id].label ?? `// ${id.toUpperCase()}`,
  hint: themes[id].hint ?? "",
  light: themes[id].colorScheme === "light"
}));
var safe = (n, v) => assertSafeCssValue(v, `theme.${n}`);
var safeFont = (n, v) => {
  if (typeof v === "string" && /^[^"']*(?:"[\w \-.]+"[^"']*|'[\w \-.]+'[^"']*)*$/.test(v)) {
    assertSafeCssValue(v.replace(/["']/g, ""), `theme.${n}`);
    return v;
  }
  return assertSafeCssValue(v, `theme.${n}`);
};
var DEFAULT_MOTION = {
  fast: "120ms",
  base: "180ms",
  easing: "cubic-bezier(0.2, 0, 0, 1)"
};
function themeCssVars(theme) {
  const fx = theme.effects ?? {};
  const el2 = theme.elevation ?? {};
  const mo = theme.motion ?? {};
  const primary = hasOwn(theme.tones, "primary") ? theme.tones["primary"].solid : theme.ink;
  const card = theme.radii.card;
  const dark = theme.colorScheme === "dark";
  const glowy = ["neon", "terminal", "volt"].includes(theme.name);
  const vars = {
    "--fk-shadow-rgb": safe("shadow.rgb", dark ? "0 0 0" : "15 23 42"),
    "--fk-shadow-k": safe("shadow.k", dark ? "2.5" : "1"),
    "--fk-shadow-hl": safe("shadow.hl", dark ? "1" : "0"),
    "--fk-shadow-glow": safe(
      "shadow.glow",
      glowy ? `color-mix(in srgb, ${primary} 40%, transparent)` : "transparent"
    ),
    "--fk-theme-canvas": safe("canvas", theme.canvas),
    "--fk-theme-panel": safe("panel", theme.panel),
    "--fk-theme-ink": safe("ink", theme.ink),
    "--fk-theme-muted-text": safe("mutedText", theme.mutedText),
    "--fk-theme-font-sans": safeFont("fonts.sans", theme.fonts.sans),
    "--fk-theme-font-mono": safeFont("fonts.mono", theme.fonts.mono),
    "--fk-theme-font-display": safeFont(
      "fonts.display",
      theme.fonts.display ?? theme.fonts.sans
    ),
    "--fk-theme-radius-sm": safe("radii.sm", theme.radii.sm ?? "4px"),
    "--fk-theme-radius-md": safe("radii.md", theme.radii.md ?? "8px"),
    "--fk-theme-radius-card": safe("radii.card", card),
    "--fk-theme-radius-pill": safe("radii.pill", theme.radii.pill),
    "--fk-theme-glow": safe("effects.glow", fx.glow ?? "none"),
    "--fk-theme-scanlines": safe("effects.scanlines", fx.scanlines ?? "none"),
    "--fk-theme-grid": safe("effects.grid", fx.grid ?? "none"),
    "--fk-theme-elevation-flat": safe("elevation.flat", el2.flat ?? "none"),
    "--fk-theme-elevation-raised": safe(
      "elevation.raised",
      el2.raised ?? "0 2px 8px rgba(0, 0, 0, 0.12)"
    ),
    "--fk-theme-elevation-overlay": safe(
      "elevation.overlay",
      el2.overlay ?? "0 12px 32px rgba(0, 0, 0, 0.24)"
    ),
    "--fk-theme-motion-fast": safe("motion.fast", mo.fast ?? DEFAULT_MOTION.fast),
    "--fk-theme-motion-base": safe("motion.base", mo.base ?? DEFAULT_MOTION.base),
    "--fk-theme-motion-easing": safe(
      "motion.easing",
      mo.easing ?? DEFAULT_MOTION.easing
    ),
    "--fk-theme-focus-ring": safe(
      "focus",
      `0 0 0 2px ${theme.canvas}, 0 0 0 4px ${primary}`
    )
  };
  return vars;
}

export { HOVER_SHADOW, PUZZLE_INSET, SHADOW_STACK, assertSafeCssValue, baseFrameStyle, bw, createTone, darkThemeNames, dividerLabelStyle, dividerLabelledStyles, dividerLineStyles, dividerLineStylesFromColors, dividerVariants, elevationNames, elevations, emberTheme, frameClassName, frameDefaults, frameStyles, fromScale, getTheme, gisTheme, glacierTheme, gridTheme, harborTheme, hasOwn, isLightTheme, isSafeCssValue, lightThemeNames, meadowTheme, mix, mixHex, neonTheme, normalisePuzzleEdges, puzzleBoardEdges, puzzleContentInsets, puzzleEdgeKinds, puzzleMask, puzzlePiecePath, radii, resolveTone, shapeNames, shapes, space, stripUndefined, terminalTheme, themeCssVars, themeNames, themeSkins, themes, toCssText, toLength, toUnitStyle, tones, validateToneSlots, variantNames, variants, voltTheme };
