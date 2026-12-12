// Shared helpers for the transient-flow tab: API access, decoding, colour maps.

export const FLOW_API = "http://127.0.0.1:8002";
export const FIELDS = ["u", "v", "w", "p"];
export const FIELD_INFO = {
  u: { name: "u — lateral velocity", unit: "m/s" },
  v: { name: "v — streamwise velocity", unit: "m/s" },
  w: { name: "w — vertical velocity", unit: "m/s" },
  p: { name: "p — kinematic pressure", unit: "m²/s²" },
};
export const MODEL_COLORS = {
  baseline: "#8aa0b8",
  mirror: "#f2b134",
  physics: "#4fc3a1",
  physics_mirror: "#e2557a",
  full: "#6f8cff",
};
export const modelColor = (k) => MODEL_COLORS[k] || "#c9d3de";

export async function api(path, options) {
  let res;
  try {
    res = await fetch(`${FLOW_API}${path}`, options);
  } catch {
    throw new Error(
      "Cannot reach the flow prediction server on port 8002. Start it with: " +
        "python -m uvicorn backend.flow_api:app --port 8002"
    );
  }
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const j = await res.json();
      if (j.detail) detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* not JSON */
    }
    throw new Error(detail);
  }
  return res;
}

export function decodeF32(b64) {
  const bin = atob(b64);
  const buf = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
  return new Float32Array(buf.buffer);
}

export function decodeMask(b64, n) {
  const bin = atob(b64);
  const out = new Uint8Array(n);
  for (let i = 0; i < n; i++) out[i] = (bin.charCodeAt(i >> 3) >> (7 - (i & 7))) & 1;
  return out;
}

// Perceptually ordered colour maps (piecewise linear between anchor colours).
const MAPS = {
  turbo: [
    [48, 18, 59], [65, 69, 171], [70, 117, 237], [57, 162, 252], [27, 207, 212],
    [36, 236, 166], [97, 252, 108], [164, 252, 59], [209, 232, 52], [243, 198, 58],
    [254, 155, 45], [243, 99, 21], [217, 56, 6], [177, 25, 1], [122, 4, 3],
  ],
  diverging: [
    [33, 102, 172], [103, 169, 207], [209, 229, 240], [247, 247, 247],
    [253, 219, 199], [239, 138, 98], [178, 24, 43],
  ],
  magma: [
    [0, 0, 4], [28, 16, 68], [79, 18, 123], [129, 37, 129], [181, 54, 122],
    [229, 80, 100], [251, 135, 97], [254, 194, 135], [252, 253, 191],
  ],
};

export function colorAt(map, t) {
  const c = MAPS[map];
  const x = Math.max(0, Math.min(1, t)) * (c.length - 1);
  const i = Math.min(Math.floor(x), c.length - 2);
  const f = x - i;
  return [0, 1, 2].map((j) => Math.round(c[i][j] + f * (c[i + 1][j] - c[i][j])));
}

export function gradientCss(map) {
  const stops = [];
  for (let i = 0; i <= 10; i++) stops.push(`rgb(${colorAt(map, i / 10).join(",")}) ${i * 10}%`);
  return `linear-gradient(to right, ${stops.join(",")})`;
}

// Robust range (0.5–99.5 percentile) of channel j over fluid pixels.
export function robustRange(values, mask, j, symmetric) {
  const v = [];
  for (let i = 0; i < mask.length; i++) {
    if (!mask[i]) continue;
    const x = values[4 * i + j];
    if (Number.isFinite(x)) v.push(x);
  }
  if (!v.length) return [0, 1];
  v.sort((a, b) => a - b);
  let lo = v[Math.floor(0.005 * (v.length - 1))];
  let hi = v[Math.floor(0.995 * (v.length - 1))];
  if (symmetric) {
    const m = Math.max(Math.abs(lo), Math.abs(hi), 1e-6);
    lo = -m;
    hi = m;
  }
  if (hi - lo < 1e-9) hi = lo + 1e-6;
  return [lo, hi];
}

export const fmt = (x, d = 3) => (x == null || !Number.isFinite(x) ? "—" : x.toFixed(d));
export const mean = (a) => a.reduce((s, x) => s + x, 0) / a.length;
