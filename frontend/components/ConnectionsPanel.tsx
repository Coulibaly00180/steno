"use client";

import Link from "next/link";
import { useState } from "react";
import { api } from "../lib/api";
import type { VideoEntity } from "../lib/entityLinks";

const KIND_ORDER = ["person", "organization", "place", "date"];
const KIND_TITLES: Record<string, string> = { person: "Personnes", organization: "Organisations", place: "Lieux", date: "Dates" };

/**
 * Feuille de route n° 4, phase 2: the people, organisations, places and dates of the video, by type,
 * with how many videos of the library name each. "Masquer" removes a too general one ("France"):
 * it no longer links videos together.
 */
export default function ConnectionsPanel({ entities, status, onHidden }: {
  entities: VideoEntity[]; status: string | null; onHidden: (entityId: number) => void;
}) {
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  async function hide(entity: VideoEntity) {
    setError(""); setMessage("");
    try {
      await api(`/entities/${entity.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ hidden: true }) });
      onHidden(entity.id);
      setMessage(`« ${entity.name} » est masquée : elle ne relie plus les vidéos. Elle se retrouve dans Personnes et dates.`);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }

  if (!entities.length) return <div className="card"><p className="field-hint">{status === null || status === "STALE"
    ? "Personnes, organisations, lieux et dates : relevé en arrière-plan…"
    : "Aucune personne, organisation, aucun lieu ni date relevé dans cette vidéo."}</p></div>;

  const groups = KIND_ORDER.map(kind => ({ kind, items: entities.filter(entity => entity.kind === kind).sort((a, b) => b.videos - a.videos || b.mentions - a.mentions) }))
    .filter(group => group.items.length);
  return <div className="connections">
    {message && <p className="success-note" role="status">{message}</p>}
    {error && <div className="error" role="alert">{error}</div>}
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
