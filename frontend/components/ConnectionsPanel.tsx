"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { EntityJob, VideoEntity } from "../lib/entityLinks";

const KIND_ORDER = ["person", "organization", "place", "date"];
const KIND_TITLES: Record<string, string> = { person: "Personnes", organization: "Organisations", place: "Lieux", date: "Dates" };
const JOB_POLL_MS = 3000;

/**
 * Feuille de route n° 4, phase 2: the people, organisations, places and dates of the video, by type,
 * with how many videos of the library name each. "Masquer" removes a too general one ("France"):
 * it no longer links videos together. « Chercher plus de connexions » reads the video again in smaller blocks.
 */
export default function ConnectionsPanel({ videoId, entities, status, deep, job, onReload, onHidden }: {
  videoId: string; entities: VideoEntity[]; status: string | null; deep: boolean; job: EntityJob | null;
  onReload: () => Promise<void>; onHidden: (entityId: number) => void;
}) {
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [asking, setAsking] = useState(false);

  // A search under way: its progress, then the new entities once it is done.
  useEffect(() => {
    if (!job) return;
    const timer = window.setInterval(() => void onReload(), JOB_POLL_MS);
    return () => window.clearInterval(timer);
  }, [job, onReload]);

  async function hide(entity: VideoEntity) {
    setError(""); setMessage("");
    try {
      await api(`/entities/${entity.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ hidden: true }) });
      onHidden(entity.id);
      setMessage(`« ${entity.name} » est masquée : elle ne relie plus les vidéos. Elle se retrouve dans Personnes et dates.`);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }

  async function searchMore() {
    setError(""); setMessage(""); setAsking(true);
    try { await api(`/videos/${videoId}/entities/deep`, { method: "POST" }); await onReload(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setAsking(false); }
  }

  const deeper = status !== null && <div className="card connections-deeper">
    {job
      ? <div className="connections-job">
        <p className="field-hint" role="status">{deep
          ? "Recherche de connexions en cours. Elle passe après les analyses et ne les ralentit pas."
          : "Relevé en arrière-plan en cours. Il passe après les analyses et ne les ralentit pas."}</p>
        <div className="progress-track small" role="progressbar" aria-label={deep ? "Recherche de connexions" : "Relevé"} aria-valuemin={0} aria-valuemax={100} aria-valuenow={job.progress ?? 0}><div style={{ width: `${job.progress ?? 0}%` }} /></div>
        {job.status === "QUEUED" && <span className="field-hint">En attente dans la file…</span>}
      </div>
      : deep
        ? <p className="field-hint">Recherche de connexions faite : la vidéo a été relue par petits passages. Ses prochains relevés se feront aussi par petits passages.</p>
        : <>
          <p className="field-hint">Le relevé en arrière-plan lit la vidéo par grands passages et peut manquer des noms. « Chercher plus de connexions » la relit par petits passages : plus de noms, mais plus de temps.</p>
          <button type="button" className="btn small" onClick={() => void searchMore()} disabled={asking}>{asking ? "Lancement…" : "Chercher plus de connexions"}</button>
        </>}
  </div>;

  if (!entities.length) return <div className="connections">
    {error && <div className="error" role="alert">{error}</div>}
    {!(job && deeper) && <div className="card"><p className="field-hint">{status === null || status === "STALE"
      ? "Personnes, organisations, lieux et dates : relevé en arrière-plan…"
      : "Aucune personne, organisation, aucun lieu ni date relevé dans cette vidéo."}</p></div>}
    {(status === "READY" || job) && deeper}
  </div>;

  const groups = KIND_ORDER.map(kind => ({ kind, items: entities.filter(entity => entity.kind === kind).sort((a, b) => b.videos - a.videos || b.mentions - a.mentions) }))
    .filter(group => group.items.length);
  return <div className="connections">
    {message && <p className="success-note" role="status">{message}</p>}
    {error && <div className="error" role="alert">{error}</div>}
    {deeper}
    {groups.map(group => <section key={group.kind} className="card connections-group">
      <h3>{KIND_TITLES[group.kind]} <span className="muted">({group.items.length})</span></h3>
      <ul>{group.items.map(entity => <li key={entity.id}>
        <Link href={`/entities/${entity.id}`} className="entity-link">{entity.name}</Link>
        <span className="field-hint">{entity.videos > 1 ? `${entity.videos} vidéos` : "cette vidéo seulement"} · {entity.mentions} mention{entity.mentions > 1 ? "s" : ""}</span>
        <button type="button" className="text-link link-button" onClick={() => void hide(entity)} title="Trop générale : ne plus relier les vidéos par elle">Masquer</button>
      </li>)}</ul>
    </section>)}
  </div>;
}
