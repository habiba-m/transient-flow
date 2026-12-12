import { useEffect, useState } from "react";

const API = "http://127.0.0.1:8001";

export default function PhaseATrainingChart() {
  const [data, setData] = useState([]);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch(`${API}/toy/phaseA/history`)
      .then(async response => {
        if (!response.ok) {
          throw new Error("Phase A training history unavailable");
        }
        return response.json();
      })
      .then(result => {
        const rows = result.rows.map(r => ({
          epoch: Number(r.epoch),
          train: Number(r.train),
          val: Number(r.val),
        })).filter(r =>
          Number.isFinite(r.epoch) &&
          Number.isFinite(r.train) &&
          Number.isFinite(r.val)
        );

        setData(rows);
      })
      .catch(err => setError(err.message));
  }, []);

  if (error) return <p style={{color:"#ff8a8a"}}>{error}</p>;
  if (!data.length) return <p>Loading Phase A training history...</p>;

  const W = 800, H = 330;
  const left = 65, right = 25, top = 25, bottom = 50;

  const xMin = 0;
  const xMax = 2000;
  const yMax = Math.max(...data.flatMap(d => [d.train, d.val])) * 1.05;

  const x = epoch =>
    left + (epoch - xMin) / (xMax - xMin) * (W-left-right);

  const y = loss =>
    H-bottom - loss/yMax * (H-top-bottom);

  const line = key =>
    data.map((d,i) =>
      `${i === 0 ? "M" : "L"} ${x(d.epoch)} ${y(d[key])}`
    ).join(" ");

  const best = data.reduce((a,b) => b.val < a.val ? b : a);

  return (
    <div style={{
      padding: 20,
      border: "1px solid #354252",
      borderRadius: 12,
      marginBottom: 24,
      background: "#1c232d"
    }}>
      <h3>Research Model — Phase A Training</h3>

      <p style={{color:"#aab8c8", fontSize:13}}>
        Point-cloud encoder + conditional SIREN decoder.
        Trained on G01–G05, validated on G06.
        Recorded losses from the original Rivanna GPU training run.
      </p>

      <svg
        viewBox={`0 0 ${W} ${H}`}
        style={{width:"100%", maxWidth:850, display:"block"}}
        role="img"
        aria-label="Phase A training and validation loss graph"
      >
        {[0,0.25,0.5,0.75,1].map(t => {
          const loss = yMax*t;
          return (
            <g key={t}>
              <line x1={left} x2={W-right}
                y1={y(loss)} y2={y(loss)}
                stroke="#374454" strokeDasharray="4 5"/>
              <text x={left-10} y={y(loss)+4}
                textAnchor="end" fill="#b5c3d3" fontSize="12">
                {loss.toFixed(2)}
              </text>
            </g>
          );
        })}

        {[0,500,1000,1500,2000].map(epoch => (
          <g key={epoch}>
            <text x={x(epoch)} y={H-bottom+24}
              textAnchor="middle" fill="#b5c3d3" fontSize="12">
              {epoch}
            </text>
          </g>
        ))}

        <line x1={left} y1={top} x2={left}
          y2={H-bottom} stroke="#8293a6"/>
        <line x1={left} y1={H-bottom} x2={W-right}
          y2={H-bottom} stroke="#8293a6"/>

        <path d={line("train")} stroke="#50b4e9"
          strokeWidth="2.5" fill="none"/>

        <path d={line("val")} stroke="#f0ac58"
          strokeWidth="2.5" fill="none"/>

        <circle cx={x(best.epoch)} cy={y(best.val)}
          r="5" fill="#f0ac58" stroke="#fff"/>

        <text x={x(best.epoch)-8}
          y={Math.max(15,y(best.val)-12)}
          textAnchor="end" fill="#f0ac58" fontSize="12">
          Best: epoch {best.epoch}
        </text>

        <text x={W/2} y={H-8}
          textAnchor="middle" fill="#dce5ef" fontSize="13">
          Training Epoch
        </text>
      </svg>

      <div style={{
        display:"flex", gap:25, flexWrap:"wrap",
        fontSize:13, color:"#dce5ef"
      }}>
        <span style={{color:"#50b4e9"}}>● Sampled training loss</span>
        <span style={{color:"#f0ac58"}}>● G06 validation loss</span>
      </div>

      <p style={{fontSize:13,color:"#aab8c8"}}>
        Best checkpoint: epoch {best.epoch} ·
        Validation loss: {best.val.toFixed(6)} ·
        {data.length} recorded evaluations
      </p>
    </div>
  );
}
