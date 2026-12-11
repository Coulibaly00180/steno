import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";

/** An entity named in the video (GET /videos/{id}/entities); `videos`: how many videos of the library name it. */
export type VideoEntity = { id: number; name: string; kind: string; kind_label: string; mentions: number; videos: number; first_seconds: number };

/** Linked in the text: people, organisations, places. Dates are not (too many false hits: "lundi", "2024"). */
export const LINKED_KINDS = ["person", "organization", "place"];
const MIN_NAME = 3;

export type EntityMatcher = { pattern: RegExp; byName: Map<string, VideoEntity> };

const escape = (value: string) => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** One regular expression for all the names (longest first, whole words, any case), or null without names. */
export function entityMatcher(entities: VideoEntity[]): EntityMatcher | null {
  const byName = new Map<string, VideoEntity>();
  for (const entity of entities) {
    const name = entity.name.trim();
    if (LINKED_KINDS.includes(entity.kind) && name.length >= MIN_NAME && !byName.has(name.toLocaleLowerCase("fr"))) {
      byName.set(name.toLocaleLowerCase("fr"), entity);
    }
  }
  if (!byName.size) return null;
  const names = [...byName.values()].map(entity => entity.name.trim()).sort((a, b) => b.length - a.length);
  return { pattern: new RegExp(`(?<![\\p{L}\\p{N}])(${names.map(escape).join("|")})(?![\\p{L}\\p{N}])`, "giu"), byName };
}

export type EntityPiece = string | { text: string; entity: VideoEntity };

/** The text cut into plain pieces and named entities. */
export function splitEntities(text: string, matcher: EntityMatcher | null): EntityPiece[] {
  if (!matcher || !text) return [text];
  const pieces: EntityPiece[] = [];
  let cursor = 0;
  for (const match of text.matchAll(matcher.pattern)) {
    const entity = matcher.byName.get(match[0].toLocaleLowerCase("fr"));
    if (!entity || match.index === undefined) continue;
    if (match.index > cursor) pieces.push(text.slice(cursor, match.index));
    pieces.push({ text: match[0], entity });
    cursor = match.index + match[0].length;
  }
  if (cursor < text.length) pieces.push(text.slice(cursor));
  return pieces.length ? pieces : [text];
}

/** An extraction waiting or running for the video (« Chercher plus de connexions »). */
export type EntityJob = { id: string; status: string; progress: number };
type VideoEntities = { status: string | null; deep: boolean; job: EntityJob | null; entities: VideoEntity[] };

/** The video's entities, loaded once per video (and again when `refreshKey` changes or on `reload`), with their matcher. */
export function useVideoEntities(videoId: string | undefined, refreshKey?: unknown) {
  const [entities, setEntities] = useState<VideoEntity[]>([]);
  const [status, setStatus] = useState<string | null>(null);
  const [deep, setDeep] = useState(false);
  const [job, setJob] = useState<EntityJob | null>(null);
  const reload = useCallback(async () => {
    if (!videoId) return;
    try {
      const result = await api<VideoEntities>(`/videos/${videoId}/entities`);
      setEntities(result.entities); setStatus(result.status); setDeep(result.deep); setJob(result.job);
    } catch { setEntities([]); }
  }, [videoId]);
  useEffect(() => { void reload(); }, [reload, refreshKey]);
  const matcher = useMemo(() => entityMatcher(entities), [entities]);
  return { entities, status, deep, job, matcher, setEntities, reload };
}
