"use client";

import { useEffect, useRef, useState, type KeyboardEvent, type TextareaHTMLAttributes } from "react";
import { api } from "../lib/api";
import { KIND_LABELS, SCOPE_MAX_VIDEOS, applyMention, matching, mentionAt, type ScopeItem, type ScopeKind } from "../lib/mentions";
import type { VideoSummary } from "./VideoTable";

type Suggestion = { kind: ScopeKind; key: string; label: string; detail: string };
type Catalog = { videos: VideoSummary[]; tags: { name: string; count: number }[]; series: { id: string; name: string; meetings: number }[] };
const KINDS: ScopeKind[] = ["video", "tag", "series", "person"];
const PERSON_DELAY_MS = 150;

function plural(count: number, word: string) { return `${count} ${word}${count > 1 ? "s" : ""}`; }

/** The processed videos an item covers. */
async function videoIdsOf(kind: ScopeKind, key: string): Promise<string[]> {
  if (kind === "video") return [key];
  const query = new URLSearchParams({ status: "COMPLETED", limit: String(SCOPE_MAX_VIDEOS) });
  query.set(kind === "tag" ? "tag" : kind === "series" ? "series_id" : "entity", key);
  return (await api<VideoSummary[]>(`/videos?${query}`)).map(video => video.id);
}

/** The library question box: « @ » followed by a few letters suggests videos, tags, series and people
 * (feuille de route n° 4, phase 5, lot C). A pick is handed to `onPick` with its videos, and its name
 * replaces what was typed. With `onPick` absent, « @ » is plain text. */
export default function MentionTextarea({ value, onValueChange, onPick, onFailure, ...props }: Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "value" | "onChange"> & {
  value: string; onValueChange: (value: string) => void; onPick?: (item: ScopeItem) => void; onFailure?: (message: string) => void;
}) {
  const box = useRef<HTMLTextAreaElement>(null);
  const [caret, setCaret] = useState(0);
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [people, setPeople] = useState<Suggestion[]>([]);
  const [active, setActive] = useState(0);
  // « Échap » closes the list until another « @ » is typed.
  const [dismissed, setDismissed] = useState<number | null>(null);
  const mention = onPick ? mentionAt(value, caret) : null;
  const open = !!mention && mention.start !== dismissed;
  const query = mention?.query ?? "";

  useEffect(() => {
    if (!open || catalog) return;
    Promise.all([
      api<VideoSummary[]>(`/videos?status=COMPLETED&limit=${SCOPE_MAX_VIDEOS}`),
      api<Catalog["tags"]>("/tags"),
      api<Catalog["series"]>("/series"),
    ]).then(([videos, tags, series]) => setCatalog({ videos, tags, series })).catch(() => setCatalog({ videos: [], tags: [], series: [] }));
  }, [open, catalog]);

  useEffect(() => {
    if (!open) return;
    const timer = window.setTimeout(() => {
      const search = new URLSearchParams({ kind: "person" });
      if (query.trim()) search.set("q", query.trim());
      api<{ id: number; name: string; videos: number }[]>(`/entities?${search}`)
        .then(rows => setPeople(matching(rows, query, row => row.name).map(row => ({ kind: "person" as const, key: String(row.id), label: row.name, detail: plural(row.videos, "vidéo") }))))
        .catch(() => setPeople([]));
    }, PERSON_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [open, query]);

  const suggestions: Suggestion[] = !open || !catalog ? [] : [
    ...matching(catalog.videos, query, video => video.original_filename).map(video => ({ kind: "video" as const, key: video.id, label: video.original_filename, detail: "" })),
    ...matching(catalog.tags, query, tag => tag.name).map(tag => ({ kind: "tag" as const, key: tag.name, label: tag.name, detail: plural(tag.count, "vidéo") })),
    ...matching(catalog.series, query, series => series.name).map(series => ({ kind: "series" as const, key: series.id, label: series.name, detail: plural(series.meetings, "réunion") })),
    ...people,
  ];
  const shown = open && suggestions.length > 0;
  const current = Math.min(active, suggestions.length - 1);

  useEffect(() => { setActive(0); }, [query]);

  async function pick(suggestion: Suggestion) {
    if (!mention || !onPick) return;
    const next = applyMention(value, mention, suggestion.label);
    onValueChange(next.text); setCaret(next.caret);
    requestAnimationFrame(() => { box.current?.focus(); box.current?.setSelectionRange(next.caret, next.caret); });
    try { onPick({ kind: suggestion.kind, key: suggestion.key, label: suggestion.label, videoIds: await videoIdsOf(suggestion.kind, suggestion.key) }); }
    catch (reason) { onFailure?.(reason instanceof Error ? reason.message : String(reason)); }
  }

  function keyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (!shown) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setActive((current + (event.key === "ArrowDown" ? 1 : suggestions.length - 1)) % suggestions.length);
    } else if (event.key === "Enter" || event.key === "Tab") {
      event.preventDefault(); void pick(suggestions[current]);
    } else if (event.key === "Escape") {
      event.preventDefault(); setDismissed(mention!.start);
    }
  }

  const listId = `${props.id ?? "question"}-mentions`;
  return <div className="mention-field">
    <textarea {...props} ref={box} value={value}
      onChange={event => { onValueChange(event.target.value); setCaret(event.target.selectionStart); if (dismissed !== null && !event.target.value.includes("@")) setDismissed(null); }}
      onSelect={event => setCaret(event.currentTarget.selectionStart)}
      onKeyDown={keyDown} onBlur={() => setDismissed(mention?.start ?? null)} onFocus={() => setDismissed(null)}
      role={onPick ? "combobox" : undefined} aria-autocomplete={onPick ? "list" : undefined} aria-expanded={onPick ? shown : undefined}
      aria-controls={shown ? listId : undefined} aria-activedescendant={shown ? `${listId}-${current}` : undefined} />
    {open && catalog && !suggestions.length && query.trim() && <div className="mention-menu" role="status">
      <p className="field-hint mention-empty">Aucune vidéo, aucun tag, aucune série ni personne ne correspond à « {query.trim()} ».</p>
    </div>}
    {shown && <ul className="mention-menu" id={listId} role="listbox" aria-label="Limiter la question à…">
      {KINDS.filter(kind => suggestions.some(item => item.kind === kind)).map(kind => <li key={kind} role="presentation">
        <span className="mention-kind" aria-hidden="true">{KIND_LABELS[kind]}</span>
        <ul role="group" aria-label={KIND_LABELS[kind]}>{suggestions.map((suggestion, index) => suggestion.kind === kind && <li
          key={`${suggestion.kind}-${suggestion.key}`} id={`${listId}-${index}`} role="option" aria-selected={index === current}
          className={index === current ? "active" : undefined}
          onMouseDown={event => { event.preventDefault(); void pick(suggestion); }} onMouseEnter={() => setActive(index)}>
          <span>{suggestion.label}</span>{suggestion.detail && <span className="muted">{suggestion.detail}</span>}
        </li>)}</ul>
      </li>)}
    </ul>}
  </div>;
}
