import { useState } from "react";
import CarApp from "./CarApp";
import ToyDataset from "./components/ToyDataset";
import FlowLab from "./components/FlowLab";
import ErrorBoundary from "./ErrorBoundary";
import "./App.css";

function App() {
  const [activeTab, setActiveTab] = useState("flow");

  return (
    <div className="aerogen-root">
      <nav className="aerogen-tabs">
        <span className="aerogen-tabs-brand">AeroGen</span>

        <button
          className={activeTab === "cars" ? "active" : ""}
          onClick={() => setActiveTab("cars")}
        >
          F1 Cars
        </button>

        <button
          className={activeTab === "toy" ? "active" : ""}
          onClick={() => setActiveTab("toy")}
        >
          Steady Flow
        </button>

        <button
          className={activeTab === "flow" ? "active" : ""}
          onClick={() => setActiveTab("flow")}
        >
          Transient Flow
        </button>
      </nav>

      <div className="aerogen-tab-content">
        <div
          style={{
            display: activeTab === "cars" ? "contents" : "none",
          }}
        >
          <CarApp />
        </div>

        {activeTab === "toy" && <ToyDataset />}
        {activeTab === "flow" && (
          <ErrorBoundary name="the Transient Flow tab">
            <FlowLab />
          </ErrorBoundary>
        )}
      </div>
    </div>
  );
}

export default App;
