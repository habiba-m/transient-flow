import { useEffect, useRef } from "react";
import { colorAt, gradientCss, fmt, modelColor } from "./flowUtils";

// Field image on the z = 0 plane. Grid is (ny rows along y = streamwise, nx cols along x = lateral);
// drawn with the flow going left -> right and x pointing up.
export function FieldImage({ values, mask, shape, channel, range, map, overlay, label, error }) {
  const ref = useRef(null);
  const [ny, nx] = shape;

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas || !values) return;
    canvas.width = ny;
    canvas.height = nx;
    const ctx = canvas.getContext("2d");
    const img = ctx.createImageData(ny, nx);
    const [lo, hi] = range;
    const span = hi - lo || 1;
    for (let iy = 0; iy < ny; iy++) {
      for (let ix = 0; ix < nx; ix++) {
        const i = iy * nx + ix;
        const o = 4 * ((nx - 1 - ix) * ny + iy);
        const v = values[4 * i + channel];
        if (!mask[i] || !Number.isFinite(v)) {
          img.data[o] = 70; img.data[o + 1] = 76; img.data[o + 2] = 86; img.data[o + 3] = 255;
          continue;
        }
        const [r, g, b] = colorAt(map, (v - lo) / span);
        img.data[o] = r; img.data[o + 1] = g; img.data[o + 2] = b; img.data[o + 3] = 255;
      }
    }
    ctx.putImageData(img, 0, 0);
  }, [values, mask, ny, nx, channel, range, map]);

  return (
    <figure className="flow-figure">
      <figcaption>{label}</figcaption>
      <div className="flow-canvas-wrap">
        <canvas ref={ref} className="flow-canvas" />
        {overlay}
      </div>
      <Colorbar map={map} range={range} error={error} />
    </figure>
  );
}

export function Colorbar({ map, range, error }) {
  return (
    <div className="flow-colorbar">
      <span>{fmt(range[0], 1)}</span>
      <div className="flow-colorbar-bar" style={{ background: gradientCss(map) }} />
      <span>{fmt(range[1], 1)}</span>
      {error && <em> |prediction − CFD|</em>}
    </div>
  );
}

// Points (supernodes or physics-slice assignments) on top of a FieldImage.
export function EncoderOverlay({ view, extent }) {
  if (!view) return null;
  const [x0, x1, y0, y1] = extent;
  const palette = (s) => `hsl(${(s * 137.5) % 360}, 85%, 60%)`;
  return (
    <svg className="flow-overlay" viewBox="0 0 100 100" preserveAspectRatio="none">
      {view.xy.map(([x, y], i) => {
        if (x < x0 || x > x1 || y < y0 || y > y1) return null;
        const cx = ((y - y0) / (y1 - y0)) * 100;
        const cy = (1 - (x - x0) / (x1 - x0)) * 100;
        return view.kind === "supernode" ? (
          <circle key={i} cx={cx} cy={cy} r={0.6} fill="none" stroke="#fff" strokeWidth={0.25} />
        ) : (
          <circle key={i} cx={cx} cy={cy} r={0.45} fill={palette(view.slice[i])} />
        );
      })}
    </svg>
  );
}

// Simple multi-series line chart. series: [{key, label, color, points: [[x, y], ...]}]
export function LineChart({ series, xLabel, yLabel, marker, height = 190, logY = false }) {
  const W = 520, H = height, L = 46, R = 10, T = 10, B = 32;
  const all = series.flatMap((s) => s.points).filter((p) => Number.isFinite(p[1]) && (!logY || p[1] > 0));
  if (!all.length) return <p className="toy-muted">No data.</p>;
  const xs = all.map((p) => p[0]), ys = all.map((p) => (logY ? Math.log10(p[1]) : p[1]));
  const xmin = Math.min(...xs), xmax = Math.max(...xs);
  let ymin = Math.min(...ys), ymax = Math.max(...ys);
  if (!logY) ymin = Math.min(0, ymin);
  const pad = (ymax - ymin) * 0.08 || 0.1;
  ymax += pad;
  if (logY) ymin -= pad;
  const sx = (x) => L + ((x - xmin) / (xmax - xmin || 1)) * (W - L - R);
  const sy = (y) => T + (1 - ((logY ? Math.log10(y) : y) - ymin) / (ymax - ymin || 1)) * (H - T - B);
  const ticks = 4;
  return (
    <svg className="flow-chart" viewBox={`0 0 ${W} ${H}`}>
      {Array.from({ length: ticks + 1 }, (_, i) => {
        const v = ymin + (i / ticks) * (ymax - ymin);
        const y = T + (1 - i / ticks) * (H - T - B);
        return (
          <g key={i}>
            <line x1={L} x2={W - R} y1={y} y2={y} stroke="#2c3744" />
            <text x={L - 6} y={y + 4} textAnchor="end">{logY ? fmt(10 ** v, 2) : fmt(v, 2)}</text>
          </g>
        );
      })}
      <text x={L} y={H - 8}>{fmt(xmin, 0)}</text>
      <text x={W - R} y={H - 8} textAnchor="end">{fmt(xmax, 0)}</text>
      <text x={(L + W) / 2} y={H - 8} textAnchor="middle">{xLabel}</text>
      <text x={12} y={H / 2} transform={`rotate(-90 12 ${H / 2})`} textAnchor="middle">{yLabel}</text>
      {marker != null && <line x1={sx(marker)} x2={sx(marker)} y1={T} y2={H - B} stroke="#fff" strokeDasharray="3 3" />}
      {series.map((s) => (
        <polyline
          key={s.key}
          fill="none"
          stroke={s.color}
          strokeWidth={s.bold ? 2.6 : 1.6}
          strokeDasharray={s.dashed ? "5 4" : undefined}
          points={s.points.filter((p) => Number.isFinite(p[1]) && (!logY || p[1] > 0))
            .map((p) => `${sx(p[0])},${sy(p[1])}`).join(" ")}
        />
      ))}
    </svg>
  );
}

export function Legend({ items }) {
  return (
    <div className="flow-legend">
      {items.map((s) => (
        <span key={s.key}>
          <i style={{ background: s.color }} /> {s.label}
        </span>
      ))}
    </div>
  );
}

// Grouped bars: groups = fields, bars = models.
export function GroupedBars({ groups, models, values, selected }) {
  const W = 520, H = 200, L = 40, B = 28, T = 10;
  const max = Math.max(...Object.values(values).flat().filter(Number.isFinite), 1e-6) * 1.1;
  const gw = (W - L) / groups.length;
  const bw = (gw * 0.8) / models.length;
  return (
    <svg className="flow-chart" viewBox={`0 0 ${W} ${H}`}>
      {[0, 0.25, 0.5, 0.75, 1].map((f) => {
        const y = T + (1 - f) * (H - T - B);
        return (
          <g key={f}>
            <line x1={L} x2={W} y1={y} y2={y} stroke="#2c3744" />
            <text x={L - 6} y={y + 4} textAnchor="end">{fmt(f * max, 2)}</text>
          </g>
        );
      })}
      {groups.map((g, gi) => (
        <g key={g}>
          {models.map((m, mi) => {
            const v = values[m]?.[gi];
            if (!Number.isFinite(v)) return null;
            const h = (v / max) * (H - T - B);
            const x = L + gi * gw + gw * 0.1 + mi * bw;
            return (
              <rect key={m} x={x} y={H - B - h} width={bw - 2} height={h} fill={modelColor(m)}
                opacity={selected && selected !== m ? 0.45 : 1}>
                <title>{`${m} ${g}: ${fmt(v)}`}</title>
              </rect>
            );
          })}
          <text x={L + gi * gw + gw / 2} y={H - 8} textAnchor="middle">{g}</text>
        </g>
      ))}
    </svg>
  );
}
