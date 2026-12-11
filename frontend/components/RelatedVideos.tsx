"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, formatDuration } from "../lib/api";
import { Icon } from "./Icons";

type Reason = { kind: string; label: string; names: string[] };
type Related = { video_id: string; title: string; created_at: string; duration_seconds: number; score: number; reasons: Reason[] };

/** Feuille de route n° 4, phase 2: the closest videos of the library, and why (same people, topic, series). */
export default function RelatedVideos({ videoId, refreshKey }: { videoId: string; refreshKey?: unknown }) {
  const [state, setState] = useState<{ computed: boolean; videos: Related[] } | null>(null);

  useEffect(() => {
    api<{ computed: boolean; videos: Related[] }>(`/videos/${videoId}/related?limit=5`).then(setState).catch(() => setState(null));
  }, [videoId, refreshKey]);

  if (!state) return null;
  return <section className="card related-videos" aria-labelledby="related-title">
    <h2 id="related-title"><Icon name="link" size={15} /> Vidéos liées</h2>
    {!state.videos.length
      ? <p className="muted">{state.computed ? "Aucune autre vidéo ne partage de personnes, d'organisations ou de sujet avec celle-ci." : "Recherche des vidéos liées en arrière-plan…"}</p>
      : <ul className="related-list">{state.videos.map(video => <li key={video.video_id}>
        <Link href={`/videos/${video.video_id}`} className="related-title">{video.title}</Link>
        <span className="field-hint"> · {formatDuration(video.duration_seconds).replace(/^00:/, "")} · {new Date(video.created_at).toLocaleDateString("fr-FR")}</span>
        <div className="related-reasons">{video.reasons.map(reason => <span key={reason.kind} className="pill">{reason.label}{reason.names.length ? ` : ${reason.names.join(", ")}` : ""}</span>)}</div>
      </li>)}</ul>}
    {!!state.videos.length && <Link className="text-link related-graph-link" href={`/graph?center=${videoId}`}>Voir dans le graphe</Link>}
  </section>;
}
