import { useEffect, useMemo, useState } from "react";
import {
  api, decodeF32, decodeMask, FIELDS, FIELD_INFO, fmt, mean, modelColor, robustRange,
} from "./flowUtils";
import { EncoderOverlay, FieldImage, GroupedBars, Legend, LineChart } from "./FlowCharts";
import FlowUpload from "./FlowUpload";

const MESH_LABEL = { m00: "mesh m00 (seen in training)", m02: "mesh m02 (never seen)" };
const SPLIT_TEXT = {
  test: "held-out test run for this model",
  val: "validation run for this model",
  train: "this run was in this model's TRAINING set",
  unused: "not used by this model",
};

export default function FlowLab() {
  const [manifest, setManifest] = useState(null);
  const [loadError, setLoadError] = useState("");
  const [model, setModel] = useState("");
  const [run, setRun] = useState("");
  const [frame, setFrame] = useState(0);
  const [mode, setMode] = useState("recon");
  const [field, setField] = useState("u");
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showEncoder, setShowEncoder] = useState(false);
  const [encoderView, setEncoderView] = useState(null);
  const [view, setView] = useState("explore");

  useEffect(() => {
    api("/flow/manifest")
      .then((r) => r.json())
      .then((m) => {
        setManifest(m);
        const keys = Object.keys(m.models);
        setModel(keys.includes("full") ? "full" : keys[keys.length - 1]);
        const r0 = m.runs.find((r) => r.name.includes("m02")) || m.runs[0];
        setRun(r0.name);
      })
      .catch((e) => setLoadError(e.message));
  }, []);

  const runMeta = manifest?.runs.find((r) => r.name === run);
  const modelMeta = manifest?.models[model];
  const nFrames = runMeta?.frames.length || 0;

  useEffect(() => {
    if (modelMeta && !modelMeta.has_rollout && mode === "rollout") setMode("recon");
  }, [modelMeta, mode]);
  useEffect(() => {
    if (frame >= nFrames && nFrames) setFrame(nFrames - 1);
  }, [nFrames, frame]);

  // run the model (debounced so dragging the time slider does not flood the server)
  useEffect(() => {
    if (!model || !run || frame >= nFrames) return;
    let cancelled = false;
    const t = setTimeout(() => {
      setBusy(true);
      setError("");
      api("/flow/predict", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model, run, frame, mode }),
      })
        .then((r) => r.json())
        .then((j) => {
          if (cancelled) return;
          const n = j.shape[0] * j.shape[1];
          setResult({ ...j, predV: decodeF32(j.pred), gtV: decodeF32(j.gt), mask: decodeMask(j.fluid, n) });
        })
        .catch((e) => !cancelled && setError(e.message))
        .finally(() => !cancelled && setBusy(false));
    }, 180);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [model, run, frame, mode, nFrames]);

  useEffect(() => {
    if (!showEncoder || !model || !run) {
      setEncoderView(null);
      return;
    }
    api(`/flow/encoder/${model}/${run}/${frame}`)
      .then((r) => r.json())
      .then(setEncoderView)
      .catch((e) => setError(e.message));
  }, [showEncoder, model, run, frame]);

  const j = FIELDS.indexOf(field);
  const errV = useMemo(() => {
    if (!result) return null;
    const e = new Float32Array(result.predV.length);
    for (let i = 0; i < e.length; i++) e[i] = Math.abs(result.predV[i] - result.gtV[i]);
    return e;
  }, [result]);
  const range = useMemo(
    () => (result ? robustRange(result.gtV, result.mask, j, field === "u" || field === "w") : [0, 1]),
    [result, j, field]
  );
  const errRange = useMemo(() => {
    if (!errV) return [0, 1];
    const [, hi] = robustRange(errV, result.mask, j, false);
    return [0, Math.max(hi, (range[1] - range[0]) * 0.02)];
  }, [errV, result, j, range]);

  if (loadError) {
    return (
      <div className="flow-layout">
        <main className="toy-main">
          <h2>Transient flow</h2>
          <div className="flow-error">{loadError}</div>
          <p className="toy-muted">
            The model files are expected in <code>backend/flow_model/</code> (see the README).
          </p>
        </main>
      </div>
    );
  }
  if (!manifest) return <div className="flow-layout"><main className="toy-main">Loading models…</main></div>;

  const modelKeys = Object.keys(manifest.models);
  const times = runMeta.times.map((t) => t * 1000);
  const metricKey = mode;

  // NRMSE vs time for every model on this run (all cells of the native mesh, from the export)
  const timeSeries = modelKeys
    .filter((m) => runMeta.nrmse_all_cells[m]?.[metricKey])
    .map((m) => ({
      key: m,
      label: manifest.models[m].label,
      color: modelColor(m),
      bold: m === model,
      points: runMeta.nrmse_all_cells[m][metricKey].map((v, i) => [times[i], v[j]]),
    }));
  const barValues = Object.fromEntries(
    modelKeys
      .filter((m) => runMeta.nrmse_all_cells[m]?.recon)
      .map((m) => [m, FIELDS.map((_, fj) => mean(runMeta.nrmse_all_cells[m].recon.map((v) => v[fj])))])
  );
  const curves = modelKeys
    // same 20k-step budget only (the long run would squash the x axis)
    .filter((m) => manifest.models[m].log?.length && manifest.models[m].steps <= 30000)
    .map((m) => ({
      key: m, label: manifest.models[m].label, color: modelColor(m), bold: m === model,
      points: manifest.models[m].log.map((r) => [r.step, r.val_nrmse]),
    }));

  return (
    <div className="flow-layout">
      <aside className="toy-sidebar flow-sidebar">
        <h2>Transient flow</h2>
        <p className="toy-muted">
          3D airflow around an ellipsoid under a changing inflow (550 ms, 5 ms steps). A neural network
          reconstructs velocity and pressure everywhere from a sparse sample of CFD cells, or forecasts
          it forward in time from one snapshot.
        </p>

        <div className="flow-tabs">
          <button className={view === "explore" ? "active" : ""} onClick={() => setView("explore")}>Explore runs</button>
          <button className={view === "upload" ? "active" : ""} onClick={() => setView("upload")}>Upload data</button>
        </div>

        <label htmlFor="flow-model">Model</label>
        <select id="flow-model" value={model} onChange={(e) => setModel(e.target.value)}>
          {modelKeys.map((m) => (
            <option key={m} value={m}>{manifest.models[m].label}</option>
          ))}
        </select>
        {modelMeta && (
          <div className="toy-details">
            <p><b>Encoder:</b> {modelMeta.encoder === "physics" ? "Physics-Attention (64 slices)" : "1,024 kNN supernodes + transformer"}</p>
            <p><b>Mirror augmentation:</b> {modelMeta.mirror > 0 ? "yes" : "no"}</p>
            <p><b>Training:</b> {modelMeta.steps.toLocaleString()} steps · {(modelMeta.n_params / 1e6).toFixed(2)} M params</p>
            <p><b>Best val NRMSE:</b> {fmt(modelMeta.val_nrmse)}</p>
          </div>
        )}

        {view === "explore" && (
          <>
            <label htmlFor="flow-run">CFD run</label>
            <select id="flow-run" value={run} onChange={(e) => setRun(e.target.value)}>
              {["m00", "m02"].map((mesh) => (
                <optgroup key={mesh} label={MESH_LABEL[mesh]}>
                  {manifest.runs.filter((r) => r.mesh === mesh).map((r) => (
                    <option key={r.name} value={r.name}>{r.flow.replace(/^s\d+_/, "")} ({r.name})</option>
                  ))}
                </optgroup>
              ))}
            </select>

            <label>Prediction mode</label>
            <div className="flow-radio">
              <label>
                <input type="radio" checked={mode === "recon"} onChange={() => setMode("recon")} />
                Reconstruct (encoder sees the CFD at this time)
              </label>
              <label className={modelMeta?.has_rollout ? "" : "disabled"}>
                <input type="radio" disabled={!modelMeta?.has_rollout} checked={mode === "rollout"}
                  onChange={() => setMode("rollout")} />
                Forecast (only the first snapshot; then step 5 ms at a time)
              </label>
            </div>

            <label htmlFor="flow-time">Time: {fmt(times[frame], 0)} ms</label>
            <input id="flow-time" type="range" min={0} max={nFrames - 1} value={frame}
              onChange={(e) => setFrame(Number(e.target.value))} />
            <p className="toy-muted">
              inflow {fmt(runMeta.speed[frame], 1)} m/s, yaw {fmt(runMeta.yaw[frame], 1)}°
            </p>

            <label>Field</label>
            <div className="flow-fields">
              {FIELDS.map((f) => (
                <button key={f} className={f === field ? "active" : ""} onClick={() => setField(f)}>{f}</button>
              ))}
            </div>

            <label className="toy-check">
              <input type="checkbox" checked={showEncoder} onChange={(e) => setShowEncoder(e.target.checked)} />
              Show what the encoder looks at
            </label>
          </>
        )}
      </aside>

      <main className="toy-main">
        {view === "upload" ? (
          <FlowUpload model={model} manifest={manifest} />
        ) : (
          <>
            <div className="toy-header">
              <h2>{FIELD_INFO[field].name} on the z = 0 plane</h2>
              <p>
                {runMeta.name} · {MESH_LABEL[runMeta.mesh]} · {runMeta.n_cells.toLocaleString()} cells ·
                t = {fmt(times[frame], 0)} ms · flow left → right
              </p>
            </div>
            {result && (
              <div className={`flow-badge ${result.split}`}>
                {SPLIT_TEXT[result.split] || result.split}
                {mode === "rollout" && " · forecast from t = 0 ms"}
              </div>
            )}
            {error && <div className="flow-error">{error}</div>}

            {result && (
              <div className={`flow-panels ${busy ? "busy" : ""}`}>
                <FieldImage label="CFD (OpenFOAM)" values={result.gtV} mask={result.mask} shape={result.shape}
                  channel={j} range={range} map={field === "u" || field === "w" ? "diverging" : "turbo"} />
                <FieldImage label={`Prediction — ${manifest.models[model].label}`} values={result.predV}
                  mask={result.mask} shape={result.shape} channel={j} range={range}
                  map={field === "u" || field === "w" ? "diverging" : "turbo"}
                  overlay={<EncoderOverlay view={encoderView} extent={result.extent} />} />
                <FieldImage label="Absolute error" values={errV} mask={result.mask} shape={result.shape}
                  channel={j} range={errRange} map="magma" error />
              </div>
            )}
            {encoderView && (
              <p className="toy-muted">
                {encoderView.kind === "supernode"
                  ? `White rings: the ${encoderView.n_shown} of ${encoderView.n_total} supernodes that lie within 5 cm of this plane. Each one pools its 16 nearest CFD cells.`
                  : `Colours: which of the ${encoderView.n_slices} learned physics slices each input cell near this plane is mostly assigned to (first Physics-Attention layer). Cells with similar flow state share a slice, even far apart.`}
              </p>
            )}

            {result && (
              <div className="flow-metrics">
                <table>
                  <thead>
                    <tr><th>NRMSE</th>{FIELDS.map((f) => <th key={f}>{f}</th>)}</tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td>this plane</td>
                      {result.nrmse_slice.map((v, i) => <td key={i} className={i === j ? "hl" : ""}>{fmt(v)}</td>)}
                    </tr>
                    <tr>
                      <td>all {runMeta.n_cells.toLocaleString()} cells</td>
                      {(result.nrmse_all_cells || [null, null, null, null]).map((v, i) => (
                        <td key={i} className={i === j ? "hl" : ""}>{fmt(v)}</td>
                      ))}
                    </tr>
                  </tbody>
                </table>
                <p className="toy-muted">
                  NRMSE = RMSE / standard deviation of the CFD field (0 is perfect; 1 is no better than
                  predicting the mean). Encoder input: {result.n_context.toLocaleString()} cells ·
                  CPU time {result.seconds.total}s.
                </p>
              </div>
            )}

            <div className="flow-grid2">
              <section className="flow-card">
                <h3>Error over time — {field}, this run, all cells</h3>
                <LineChart series={timeSeries} xLabel="time [ms]" yLabel="NRMSE" marker={times[frame]} />
                <Legend items={timeSeries} />
              </section>
              <section className="flow-card">
                <h3>Model comparison — this run (mean over time, reconstruction)</h3>
                <GroupedBars groups={FIELDS} models={Object.keys(barValues)} values={barValues} selected={model} />
                <Legend items={Object.keys(barValues).map((m) => ({ key: m, label: manifest.models[m].label, color: modelColor(m) }))} />
              </section>
              {curves.length > 0 && (
                <section className="flow-card">
                  <h3>Training: validation NRMSE vs step (equal 20k-step budget)</h3>
                  <LineChart series={curves} xLabel="training step" yLabel="val NRMSE" logY />
                  <Legend items={curves} />
                </section>
              )}
            </div>
          </>
        )}
      </main>
    </div>
  );
}
