import ToyTrainingResults from "./ToyTrainingResults";
import { useEffect, useRef, useState } from "react";

const FIELD_NAMES = ["u", "v", "w", "p"];

function FieldCanvas({ data, field, source, limits }) {
  const canvasRef = useRef(null);

  useEffect(() => {
    if (!data) return;

    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");
    const W = canvas.width;
    const H = canvas.height;

    ctx.fillStyle = "#101820";
    ctx.fillRect(0, 0, W, H);

    const j = FIELD_NAMES.indexOf(field);
    const values = data[source];
    const points = data.xyz;

    // Flow direction (+y) is horizontal. Physical x is vertical.
    const xmin = -0.9, xmax = 1.7;
    const ymin = -0.6, ymax = 0.6;

    const margin = 16;
    const scale = Math.min(
      (W - 2 * margin) / (xmax - xmin),
      (H - 2 * margin) / (ymax - ymin)
    );

    const px = (p) => W / 2 + (p[1] - (xmin + xmax) / 2) * scale;
    const py = (p) => H / 2 - (p[0] - (ymin + ymax) / 2) * scale;

    const [low, high] = limits;
    const denom = Math.max(high - low, 1e-8);

    function color(value) {
      const t = Math.max(0, Math.min(1, (value - low) / denom));

      // Blue → cyan → yellow → red
      const hue = (1 - t) * 240;
      return `hsl(${hue}, 90%, 55%)`;
    }

    // Render the real triangulated cutting surface.
    // No filled-in ellipse or artificially generated flow.
    data.triangles.forEach(([a, b, c]) => {
      const pa = points[a], pb = points[b], pc = points[c];

      if (![pa, pb, pc].every(
        p => p[1] >= xmin - 0.1 && p[1] <= xmax + 0.1 &&
             p[0] >= ymin - 0.1 && p[0] <= ymax + 0.1
      )) return;

      const value = (values[a][j] + values[b][j] + values[c][j]) / 3;

      ctx.beginPath();
      ctx.moveTo(px(pa), py(pa));
      ctx.lineTo(px(pb), py(pb));
      ctx.lineTo(px(pc), py(pc));
      ctx.closePath();
      ctx.fillStyle = color(value);
      ctx.fill();
    });

  }, [data, field, source, limits]);

  return (
    <canvas
      ref={canvasRef}
      width={660}
      height={330}
      style={{
        display: "block",
        width: "100%",
        borderRadius: 8,
        background: "#101820"
      }}
    />
  );
}

export default function ToyPrediction({ geometry }) {
  const [field, setField] = useState("v");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setData(null);
    setError("");
  }, [geometry]);

  async function predict() {
    setLoading(true);
    setError("");

    try {
      const response = await fetch(
        `http://127.0.0.1:8001/toy/predict/${geometry}`
      );

      const result = await response.json();

      if (!response.ok) {
        throw new Error(result.detail || "Prediction failed");
      }

      setData(result);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  const idx = FIELD_NAMES.indexOf(field);
  const values = data
    ? [...data.ground_truth, ...data.predicted].map(row => row[idx])
    : [];

  // Shared color range for a fair comparison.
  const sorted = values.sort((a, b) => a - b);
  const limits = sorted.length
    ? [
        sorted[Math.floor(0.01 * (sorted.length - 1))],
        sorted[Math.floor(0.99 * (sorted.length - 1))]
      ]
    : [0, 1];

  return (
    <section style={{
      marginTop: 24,
      padding: 20,
      border: "1px solid #354252",
      borderRadius: 12,
      color: "#e8edf4",
      background: "#1c232d"
    }}>
      <h2>Neural Network — CFD Flow Prediction</h2>

      <p style={{ color: "#aab8c8", fontSize: 14 }}>
        Run the trained point-cloud encoder and SIREN decoder.
        Compare reconstructed flow against OpenFOAM CFD.
      </p>

      <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
        <button
          onClick={predict}
          disabled={loading || !["G07", "G08"].includes(geometry)}
          style={{ padding: "10px 18px", cursor: "pointer" }}
        >
          {loading ? "Running PyTorch inference..." : "Predict CFD Flow"}
        </button>

        <select
          value={field}
          onChange={(e) => setField(e.target.value)}
          style={{ padding: 10 }}
        >
          <option value="u">Velocity u</option>
          <option value="v">Velocity v</option>
          <option value="w">Velocity w</option>
          <option value="p">Pressure p</option>
        </select>
      </div>

      {!["G07", "G08"].includes(geometry) && (
        <p style={{ color: "#eac276" }}>
          Prediction demo currently supports G07 and G08.
          Other geometries are available in the 3D viewer.
        </p>
      )}

      {error && <p style={{ color: "#ff8a8a" }}>{error}</p>}

      {data && (
        <>
          <p style={{ color: "#aab8c8", fontSize: 13 }}>
            {data.input_points.toLocaleString()} CFD input points →
            {" "}{data.prediction_points.toLocaleString()} predicted slice points.
            Same color scale for both panels.
          </p>

          <div style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
            gap: 16
          }}>
            <div>
              <h3>CFD Ground Truth</h3>
              <FieldCanvas data={data} field={field}
                source="ground_truth" limits={limits} />
            </div>
            <div>
              <h3>Neural Network Prediction</h3>
              <FieldCanvas data={data} field={field}
                source="predicted" limits={limits} />
            </div>
          </div>

          <p style={{ color: "#aab8c8", fontSize: 12 }}>
            Horizontal axis: flow direction (y). Vertical axis: x.
            Exact z=0 CFD cutting surface.
          </p>
        </>
      )}
      <ToyTrainingResults geometry={geometry} prediction={data} />
    </section>
  );
}
