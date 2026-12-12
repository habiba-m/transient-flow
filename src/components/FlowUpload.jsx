import { useMemo, useState } from "react";
import { api, decodeF32, decodeMask, FIELDS, FIELD_INFO, FLOW_API, fmt, robustRange, colorAt } from "./flowUtils";
import { FieldImage } from "./FlowCharts";

// Upload a CFD snapshot as a point cloud (x y z u v w p) and let the model reconstruct the full field.
export default function FlowUpload({ model, manifest }) {
  const [file, setFile] = useState(null);
  const [inflow, setInflow] = useState("");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [field, setField] = useState("v");
  const run0 = manifest.runs[0];

  async function submit(e) {
    e.preventDefault();
    setError("");
    if (!file) {
      setError("Choose a file first.");
      return;
    }
    const body = new FormData();
    body.append("file", file);
    body.append("model", model);
    body.append("inflow", inflow.trim());
    setBusy(true);
    try {
      const j = await (await api("/flow/upload", { method: "POST", body })).json();
      const n = j.shape[0] * j.shape[1];
      setResult({ ...j, predV: decodeF32(j.pred), mask: decodeMask(j.fluid, n) });
    } catch (err) {
      setResult(null);
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const j = FIELDS.indexOf(field);
  const range = useMemo(
    () => (result ? robustRange(result.predV, result.mask, j, field === "u" || field === "w") : [0, 1]),
    [result, j, field]
  );
  const map = field === "u" || field === "w" ? "diverging" : "turbo";

  return (
    <div>
      <div className="toy-header">
        <h2>Upload your own CFD snapshot</h2>
        <p>
          The model sees only the points you upload and predicts velocity and pressure everywhere. Your
          uploaded values are used as the reference to score it.
        </p>
      </div>

      <form className="flow-card flow-upload" onSubmit={submit}>
        <label>
          <span>Point cloud file (.npz, .npy or .csv): one row per cell, 7 columns <code>x y z u v w p</code>
          (metres, m/s, kinematic pressure m²/s²), at least 512 rows</span>
          <input type="file" accept=".npz,.npy,.csv,.txt" onChange={(e) => setFile(e.target.files[0] || null)} />
        </label>
        <label>
          <span>Inflow velocity <code>U,V,W</code> in m/s (not needed if the .npz has an <code>inflow</code> array).
          Streamwise is +y; e.g. <code>0,34.3,0</code></span>
          <input type="text" value={inflow} placeholder="0,34.3,0" onChange={(e) => setInflow(e.target.value)} />
        </label>
        <div className="flow-upload-row">
          <button type="submit" disabled={busy}>{busy ? "Running…" : `Predict with ${manifest.models[model].label}`}</button>
          <a href={`${FLOW_API}/flow/sample/${run0.name}/${Math.floor(run0.frames.length / 2)}`}>
            Download a sample file ({run0.name})
          </a>
        </div>
      </form>

      {error && <div className="flow-error">{error}</div>}

      {result && (
        <>
          {result.warnings.map((w) => <div key={w} className="flow-warning">{w}</div>)}
          <p className="toy-muted">
            {result.n_points.toLocaleString()} points uploaded ({result.n_encoder_points.toLocaleString()} used as
            encoder input) · inflow {fmt(result.speed, 1)} m/s, yaw {fmt(result.yaw_deg, 1)}° · {result.seconds}s on CPU
          </p>
          <div className="flow-fields">
            {FIELDS.map((f) => (
              <button key={f} className={f === field ? "active" : ""} onClick={() => setField(f)}>{f}</button>
            ))}
          </div>
          <div className="flow-panels two">
            <FieldImage label={`Prediction: ${FIELD_INFO[field].name}, z = 0 plane`} values={result.predV}
              mask={result.mask} shape={result.shape} channel={j} range={range} map={map} />
            <UploadedPoints pts={result.points_near_plane} extent={result.extent} channel={j} range={range} map={map} />
          </div>
          <div className="flow-metrics">
            <table>
              <thead><tr><th>NRMSE at your points</th>{FIELDS.map((f) => <th key={f}>{f}</th>)}</tr></thead>
              <tbody><tr><td>all uploaded points</td>{result.nrmse_points.map((v, i) => <td key={i}>{fmt(v)}</td>)}</tr></tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

function UploadedPoints({ pts, extent, channel, range, map }) {
  const [x0, x1, y0, y1] = extent;
  return (
    <figure className="flow-figure">
      <figcaption>Your data: uploaded points within 3 cm of z = 0 ({pts.xy.length})</figcaption>
      <div className="flow-canvas-wrap">
        <svg className="flow-canvas flow-points" viewBox="0 0 100 100" preserveAspectRatio="none">
          <rect width="100" height="100" fill="#464c56" />
          {pts.xy.map(([x, y], i) => {
            if (x < x0 || x > x1 || y < y0 || y > y1) return null;
            const [r, g, b] = colorAt(map, (pts.values[i][channel] - range[0]) / (range[1] - range[0] || 1));
            return (
              <circle key={i} cx={((y - y0) / (y1 - y0)) * 100} cy={(1 - (x - x0) / (x1 - x0)) * 100}
                r={0.5} fill={`rgb(${r},${g},${b})`} />
            );
          })}
        </svg>
      </div>
    </figure>
  );
}
