"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "../lib/api";
import { Icon } from "./Icons";
import TimestampText from "./TimestampText";
import type { EntityMatcher } from "../lib/entityLinks";

export type Note = { content: string; updated_at: string | null };

const json = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
// "- [ ] Rappeler Claire", "* [x] Lire le devis": a checkbox.
const CHECK = /^(\s*[-*+]\s+)\[([ xX])\]\s?(.*)$/;
const NOTE_MAX_CHARS = 200_000;

/**
 * Feuille de route n° 4, phase 2, lot D: the reader's own notes on the video, in Markdown.
 * Checkboxes can be ticked without opening the editor; times lead to the moment in the video.
 * « Ajouter à la note » in the chat appends an answer here (VideoChat).
 */
export default function NotesPanel({ videoId, duration, onSeek, entities, onSaved }: {
  videoId: string; duration: number; onSeek?: (seconds: number) => void; entities?: EntityMatcher | null;
  /** After a save from the editor (the video page shows its toast); `deleted`: the note was emptied. */
  onSaved?: (deleted: boolean) => void;
}) {
  const [note, setNote] = useState<Note | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [base, setBase] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  // Saved meanwhile (another tab, an answer added from the chat): shown beside the draft, never lost.
  const [conflict, setConflict] = useState<Note | null>(null);

  const load = useCallback(async () => {
    try { setNote(await api<Note>(`/videos/${videoId}/note`)); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }, [videoId]);
  useEffect(() => { void load(); }, [load]);

  function edit() {
    if (!note) return;
    setDraft(note.content); setBase(note.updated_at); setConflict(null); setError(""); setEditing(true);
  }

  async function save() {
    setSaving(true); setError("");
    try {
      const saved = await api<Note>(`/videos/${videoId}/note`, json("PUT", { content: draft, updated_at: base }));
      setNote(saved); setEditing(false); setConflict(null); onSaved?.(!saved.content);
    } catch (reason) {
      const current = await api<Note>(`/videos/${videoId}/note`).catch(() => null);
      if (current && current.updated_at !== base) {
        // Saving again replaces the version shown here.
        setConflict(current); setBase(current.updated_at); setNote(current);
        setError("La note a changé depuis son ouverture (une réponse du chat y a peut-être été ajoutée). Votre texte n'est pas encore enregistré : reprenez ce qui manque dans la version enregistrée ci-dessous, puis enregistrez.");
      } else setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setSaving(false); }
  }

  async function toggle(index: number) {
    if (!note) return;
    const lines = note.content.split("\n");
    const match = lines[index].match(CHECK);
    if (!match) return;
    lines[index] = `${match[1]}[${match[2] === " " ? "x" : " "}] ${match[3]}`;
    setError("");
    try { setNote(await api<Note>(`/videos/${videoId}/note`, json("PUT", { content: lines.join("\n"), updated_at: note.updated_at }))); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); await load(); }
  }

  if (note === null) return error ? <section className="card notes-panel"><h2>Note personnelle</h2><div className="error" role="alert">{error}</div><button type="button" className="btn small" onClick={() => { setError(""); void load(); }}>Réessayer</button></section> : null;
  const updated = note.updated_at ? new Date(note.updated_at).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" }) : "";
  return <section className="card notes-panel" aria-labelledby="notes-title">
    <div className="spread">
      <h2 id="notes-title">Note personnelle</h2>
      {!editing && <div className="row">
        {updated && <span className="field-hint">Modifiée le {updated}</span>}
        {note.content
          ? <button type="button" className="btn small" onClick={edit}><Icon name="edit" size={12} />Modifier</button>
          : <button type="button" className="btn small" onClick={edit}>+ Note</button>}
      </div>}
    </div>
    {error && <div className="error" role="alert">{error}</div>}
    {editing
      ? <div className="summary-edit">
        <textarea value={draft} onChange={event => setDraft(event.target.value)} rows={12} maxLength={NOTE_MAX_CHARS} aria-label="Note personnelle (Markdown)" placeholder={"Ex. :\n- [ ] Rappeler Claire pour le devis\nÀ revoir vers [00:12:30]"} autoFocus />
        <div className="row"><button type="button" className="btn primary" onClick={() => void save()} disabled={saving}>{saving ? "Enregistrement…" : "Enregistrer"}</button><button type="button" className="btn" onClick={() => { setEditing(false); setConflict(null); setError(""); }} disabled={saving}>Annuler</button><span className="field-hint">Markdown. « - [ ] » crée une case à cocher ; un horodatage comme [00:12:30] mène à ce moment de la vidéo. Une note vide est supprimée.</span></div>
        {conflict && <><h3 className="field-label">Version enregistrée</h3><div className="content-panel summary-content">{conflict.content || "(note vide)"}</div></>}
      </div>
      : note.content
        ? <div className="content-panel summary-content notes-content">{note.content.split("\n").map((line, index) => {
          const check = line.match(CHECK);
          if (check) return <label className="checkbox note-check" key={index}>
            <input type="checkbox" checked={check[2] !== " "} onChange={() => void toggle(index)} />
            <span className={check[2] !== " " ? "note-done" : undefined}><TimestampText text={check[3]} duration={duration} onSeek={onSeek} entities={entities} /></span>
          </label>;
          return <div key={index}>{line ? <TimestampText text={line} duration={duration} onSeek={onSeek} entities={entities} /> : " "}</div>;
        })}</div>
        : <p className="muted">Aucune note sur cette vidéo.</p>}
  </section>;
}
