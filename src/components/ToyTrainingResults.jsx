import PhaseATrainingChart from "./PhaseATrainingChart";
import { useEffect, useState } from "react";

const API = "http://127.0.0.1:8001";

export default function ToyTrainingResults({ geometry, prediction }) {
  const [results, setResults] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch(`${API}/toy/benchmark/results`)
      .then((r) => {
        if (!r.ok) throw new Error("Benchmark results unavailable");
        return r.json();
      })
      .then(setResults)
      .catch((e) => setError(e.message));
  }, []);

  if (!results) return (
    <p style={{ padding: 20, color: "#aab8c8" }}>
      {error || "Loading training results..."}
    </p>
  );

  const names = ["u", "v", "w", "p"];
  const baseline = results.test?.[geometry];

  const phaseA = prediction
    ? names.map((field, j) => {
        const sum = prediction.predicted.reduce((acc, row, i) => {
          const diff = row[j] - prediction.ground_truth[i][j];
          return acc + diff * diff;
        }, 0);
        return Math.sqrt(sum / prediction.predicted.length);
      })
    : null;

  return (
    <section style={{
      marginTop: 24, padding: 20,
      background: "#1c232d",
      border: "1px solid #354252",
      borderRadius: 12,
      color: "#e8edf4"
    }}>
      <h2>Neural Network Training & Evaluation</h2>
      <PhaseATrainingChart />

      <p style={{ color: "#aab8c8", fontSize: 14 }}>
        Shallow MLP baseline trained on G01–G05,
        validated on G06, tested on G07/G08.
        The Phase A model additionally uses a CFD point-cloud context.
      </p>

      

      <h3>Held-out CFD prediction comparison — {geometry}</h3>

      {baseline ? (
        <div style={{ overflowX: "auto" }}>
          <table style={{
            width: "100%",
            borderCollapse: "collapse",
            textAlign: "left",
            fontSize: 14
          }}>
            <thead>
              <tr>
                {["Field", "Shallow MLP RMSE", "Phase A RMSE"].map(h => (
                  <th key={h} style={{ padding: 12, borderBottom: "1px solid #445" }}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {names.map((field, j) => (
                <tr key={field}>
                  <td style={{ padding: 12 }}>{field}</td>
                  <td style={{ padding: 12 }}>{baseline[field].toFixed(4)}</td>
                  <td style={{ padding: 12 }}>
                    {phaseA ? phaseA[j].toFixed(4) : "Click Predict CFD Flow"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p>Benchmark available for G07 and G08.</p>
      )}

      <p style={{ fontSize: 12, color: "#aab8c8" }}>
        RMSE is measured against OpenFOAM on the same exact z=0
        cutting-plane points. Lower values indicate better reconstruction.
        Models differ in their conditioning inputs.
      </p>
    </section>
  );
}
