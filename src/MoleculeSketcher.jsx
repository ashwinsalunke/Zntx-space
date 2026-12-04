import React, { useMemo, useState } from "react";
import { Editor } from "ketcher-react";
import { StandaloneStructServiceProvider } from "ketcher-standalone/dist/binaryWasm";
import "ketcher-react/dist/index.css";

export default function MoleculeSketcher({ initial, onApply }) {
  const provider = useMemo(() => new StandaloneStructServiceProvider(), []);
  const [editor, setEditor] = useState(null);
  const [error, setError] = useState("");
  async function init(ketcher) {
    try { if (initial) await ketcher.setMolecule(initial); }
    catch { setError("The editor could not load this candidate. Start with an empty drawing or edit the SMILES below."); }
    setEditor(ketcher);
  }
  async function useDrawing() {
    try {
      const smiles = await editor.getSmiles();
      if (!smiles?.trim()) throw Error();
      onApply(smiles.trim());
    } catch { setError("Draw a supported molecular structure before importing it."); }
  }
  return <div className="vision-sketcher">
    <div className="vision-sketcher-canvas">
      <Editor staticResourcesUrl="/" structServiceProvider={provider} onInit={init} disableMacromoleculesEditor
        errorHandler={() => setError("The standalone editor could not complete this drawing action.")} />
    </div>
    {error && <p role="alert" className="science-error">{error}</p>}
    <button type="button" className="btn" onClick={useDrawing} disabled={!editor}>Use drawing as SMILES</button>
  </div>;
}
