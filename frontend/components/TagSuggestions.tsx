"use client";

import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { Icon } from "./Icons";

type Suggestion = { name: string; known: boolean };
const json = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

/**
 * Feuille de route n° 4, phase 2, lot E: tags proposed after the analysis, under the video's tags.
 * Nothing is tagged without a click; « × » dismisses one for good.
 */
export default function TagSuggestions({ videoId, tags, hasSummary, onSaved }: {
  videoId: string; tags: string[]; hasSummary: boolean; onSaved: (tags: string[]) => void;
}) {
  const [suggestions, setSuggestions] = useState<Suggestion[] | null>(null);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");

  // Again after a new summary or a change of tags (a tag typed by hand removes nothing here, the server does).
  useEffect(() => {
    api<{ suggestions: Suggestion[] }>(`/videos/${videoId}/tags/suggestions`).then(result => setSuggestions(result.suggestions)).catch(() => setSuggestions([]));
  }, [videoId, tags.length]);

  async function run(path: string, init: RequestInit) {
    setWorking(true); setError("");
    try {
      const result = await api<{ suggestions: Suggestion[]; tags?: string[] }>(path, init);
      setSuggestions(result.suggestions);
      if (result.tags) onSaved(result.tags);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setWorking(false); }
  }

  if (suggestions === null) return null;
  const shown = suggestions.filter(item => !tags.some(tag => tag.toLowerCase() === item.name.toLowerCase()));
  if (!shown.length && !hasSummary) return null;
  return <div className="tag-suggestions" aria-live="polite">
    {shown.length
      ? <>
        <span className="tag-suggestions-label">Tags suggérés</span>
        {shown.map(item => <span className="tag-chip tag-suggestion" key={item.name}>
          <button type="button" className="tag-accept" onClick={() => void run(`/videos/${videoId}/tags/suggestions/accept`, json({ name: item.name }))} disabled={working}
            aria-label={`Ajouter le tag ${item.name}`}>+ {item.name}</button>
          <button type="button" aria-label={`Ignorer le tag ${item.name}`} onClick={() => void run(`/videos/${videoId}/tags/suggestions/dismiss`, json({ name: item.name }))} disabled={working}><Icon name="close" size={10} /></button>
        </span>)}
      </>
      : <button type="button" className="btn small" onClick={() => void run(`/videos/${videoId}/tags/suggest`, { method: "POST" })} disabled={working}>{working ? "Lecture…" : "Suggérer des tags"}</button>}
    {error && <span className="tag-error" role="alert">{error}</span>}
  </div>;
}
