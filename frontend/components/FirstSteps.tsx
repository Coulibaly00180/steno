"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { doneCount, firstSteps, showFirstSteps, type FirstStepsState } from "../lib/firstSteps";

/** The home page's first steps (feuille de route n° 4, phase 5): ticked from what the library holds,
 * gone once all done or hidden. `refresh` changes when the home page reloads its videos (an import ends). */
export default function FirstSteps({ latestVideoId, refresh }: { latestVideoId: string | null; refresh?: unknown }) {
  const [state, setState] = useState<FirstStepsState | null>(null);
  const [error, setError] = useState("");
  // Hidden here, just now: the reader can take it back until they leave the page.
  const [justHidden, setJustHidden] = useState(false);

  useEffect(() => {
    api<FirstStepsState>("/settings/first-steps").then(setState).catch(() => { /* the home page works without it */ });
  }, [refresh]);

  async function setHidden(hidden: boolean) {
    setError("");
    try {
      setState(await api<FirstStepsState>("/settings/first-steps", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ hidden }) }));
      setJustHidden(hidden);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }

  if (justHidden && state?.hidden) return <p className="first-steps-hidden field-hint" role="status">Premiers pas masqués. <button type="button" className="link-button" onClick={() => void setHidden(false)}>Les afficher à nouveau</button></p>;
  if (!showFirstSteps(state)) return null;
  const steps = firstSteps(latestVideoId);
  return <section className="card first-steps" aria-labelledby="first-steps-title">
    <div className="first-steps-head">
      <h2 id="first-steps-title" className="eyebrow">Premiers pas · {doneCount(state!)} sur {steps.length}</h2>
      <button type="button" className="link-button" onClick={() => void setHidden(true)}>Masquer</button>
    </div>
    {error && <div className="error" role="alert">{error}</div>}
    <ul>{steps.map(step => {
      const done = state!.steps[step.key];
      return <li key={step.key} className={done ? "done" : undefined}>
        <span className="first-step-mark" role="img" aria-label={done ? "Fait" : "À faire"}>{done ? "✓" : ""}</span>
        <span className="first-step-text"><span>{step.label}</span><span className="field-hint">{step.hint}</span></span>
        {!done && step.href && step.action && <Link className="btn small" href={step.href}>{step.action}</Link>}
      </li>;
    })}</ul>
  </section>;
}
