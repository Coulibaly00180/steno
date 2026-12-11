"use client";

import { Fragment, memo, useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Icon } from "./Icons";
import EntityText from "./EntityText";
import type { EntityMatcher } from "../lib/entityLinks";
import { paragraphs as groupParagraphs } from "../lib/paragraphs";

export type TranscriptLine = {
  key: string; time?: string; start?: number; end?: number; id?: number; text: string;
  // Speaker label and colour (n°8); shown when it changes from the previous line.
  speakerId?: number | null; speaker?: string; color?: string;
  // Words Whisper was unsure of (n°1): [start, end, probability %] in `text`.
  doubts?: number[][];
};
export type SpeakerOption = { id: number; label: string };
type Match = { line: number; start: number; end: number };
type Hit = { match: Match; index: number };

const MIN_QUERY = 2;
const MAX_MATCHES = 1000;
const DEBOUNCE_MS = 150;
// A line scrolled to is put back in place if it ended further than this from where it was aimed
// (the last line, which cannot reach a third of the panel, stays where the end of the text puts it).
const SETTLE_PX = 24;
const SETTLE_MS = 1200;

/** Lower-cased, accent-free text plus, for each folded character, its index in the original. */
function fold(text: string): { folded: string; origin: number[] } {
  let folded = "";
  const origin: number[] = [];
  for (let index = 0; index < text.length; index++) {
    const piece = text[index].normalize("NFD").replace(/\p{M}/gu, "").toLocaleLowerCase();
    for (let offset = 0; offset < piece.length; offset++) { folded += piece[offset]; origin.push(index); }
  }
  return { folded, origin };
}

/** The line's text with its doubtful words underlined (n°1). */
function withDoubts(text: string, doubts: number[][] | undefined): ReactNode {
  if (!doubts?.length) return text;
  const parts: ReactNode[] = [];
  let cursor = 0;
  for (const [start, end, probability] of doubts) {
    if (start < cursor || end > text.length) continue;
    parts.push(text.slice(cursor, start), <span key={start} className="doubt" title={`Mot incertain : confiance ${probability} %`}>{text.slice(start, end)}</span>);
    cursor = end;
  }
  parts.push(text.slice(cursor));
  return <>{parts.map((part, index) => <Fragment key={index}>{part}</Fragment>)}</>;
}

/** Scrolls the panel (never the page) to put a line a third of the way down. Measured on screen: in the
 * reading view a line is a span inside a paragraph, whose offsetTop is not the panel's. */
function scrollToRow(container: HTMLElement, row: HTMLElement) {
  const offset = () => row.getBoundingClientRect().top - container.getBoundingClientRect().top - container.clientHeight / 3;
  container.scrollTo({ top: container.scrollTop + offset(), behavior: "smooth" });
  // Paragraphs off screen are laid out at an estimated height (content-visibility): the ones drawn on the way
  // can move the line. Once the scroll ends, put it back in place (measured: the last line of 6 h stayed out of view).
  let timer = 0;
  const settle = () => {
    container.removeEventListener("scrollend", settle);
    window.clearTimeout(timer);
    if (Math.abs(offset()) > SETTLE_PX) container.scrollTo({ top: container.scrollTop + offset() });
  };
  container.addEventListener("scrollend", settle);
  timer = window.setTimeout(settle, SETTLE_MS);
}

/** The line's text: search matches marked, else its entities linked, else its doubtful words underlined. */
function lineContent(line: TranscriptLine, hits: Hit[] | undefined, active: number, linked: ReactNode): ReactNode {
  if (!hits?.length) return linked ?? withDoubts(line.text, line.doubts);
  let cursor = 0;
  const parts = hits.flatMap(({ match, index }) => {
    const before = line.text.slice(cursor, match.start);
    cursor = match.end;
    return [before, <mark key={index} data-match={index} className={index === active ? "active" : undefined}>{line.text.slice(match.start, match.end)}</mark>];
  });
  return <>{parts.map((part, index) => <Fragment key={index}>{part}</Fragment>)}{line.text.slice(cursor)}</>;
}

/** One paragraph of the reading view (feuille de route n° 4, phase 5, lot A). Memoised: a playback update
 * re-renders the paragraph it leaves and the one it enters, not the whole 6 h transcript. */
const ReadingParagraph = memo(function ReadingParagraph({ lines, first, last, playing, doubtLine, byLine, active, linked, onSeek }: {
  lines: TranscriptLine[]; first: number; last: number;
  /** The line played or shown, when it is in this paragraph; -1 otherwise. */
  playing: number; doubtLine: number;
  byLine: Map<number, Hit[]>; active: number;
  linked: ReactNode[] | null;
  onSeek?: (line: TranscriptLine) => void;
}) {
  const head = lines[first];
  const sentences: ReactNode[] = [];
  for (let index = first; index <= last; index++) {
    const line = lines[index];
    const className = [index === playing ? "playing" : "", index === doubtLine ? "doubt-focus" : ""].filter(Boolean).join(" ") || undefined;
    sentences.push(<span key={line.key} data-line={index} className={className}>{lineContent(line, byLine.get(index), active, linked?.[index])}</span>, " ");
  }
  return <div className="reading-paragraph">
    {(head.time || head.speaker) && <div className="reading-head">
      {head.time && (onSeek && head.start !== undefined
        ? <button type="button" className="line-time mono seek" onClick={() => onSeek(head)} title="Lire à partir d'ici">{head.time}</button>
        : <span className="line-time mono">{head.time}</span>)}
      {head.speaker && head.speaker !== lines[first - 1]?.speaker && <b className="line-speaker" style={{ color: head.color }}>{head.speaker}</b>}
    </div>}
    <p>{sentences}</p>
  </div>;
});

function findMatches(lines: TranscriptLine[], query: string): { matches: Match[]; truncated: boolean } {
  const needle = fold(query.trim()).folded;
  const matches: Match[] = [];
  if (needle.length < MIN_QUERY) return { matches, truncated: false };
  for (let line = 0; line < lines.length; line++) {
    const { folded, origin } = fold(lines[line].text);
    let from = folded.indexOf(needle);
    while (from !== -1) {
      if (matches.length === MAX_MATCHES) return { matches, truncated: true };
      matches.push({ line, start: origin[from], end: origin[from + needle.length - 1] + 1 });
      from = folded.indexOf(needle, from + needle.length);
    }
  }
  return { matches, truncated: false };
}

export default function TranscriptSearch({ lines, paragraphs = false, query, onQueryChange, empty, label, playing = -1, onSeek, onEdit, toolbar, speakers = [], entities }: {
  lines: TranscriptLine[];
  /** Reading view: the lines grouped into paragraphs (by speaker, pause and length). Not while correcting. */
  paragraphs?: boolean;
  query: string;
  onQueryChange: (value: string) => void;
  empty: string;
  label: string;
  /** Index of the line being played, highlighted and followed. */
  playing?: number;
  onSeek?: (line: TranscriptLine) => void;
  /** Present when the lines can be corrected; resolves once saved. */
  onEdit?: (line: TranscriptLine, text: string, speakerId: number | null) => Promise<void>;
  toolbar?: ReactNode;
  /** Speakers a corrected line can be given. */
  speakers?: SpeakerOption[];
  /** People, organisations and places of the video, linked to their page (feuille de route n° 4, phase 2). */
  entities?: EntityMatcher | null;
}) {
  // Built once per transcript, not at each playback update (6 h videos are the nominal case).
  // A line with doubtful words keeps their underlining instead.
  const linked = useMemo(() => entities
    ? lines.map(line => line.doubts?.length ? null : <EntityText text={line.text} matcher={entities} />)
    : null, [lines, entities]);
  const [debounced, setDebounced] = useState(query);
  const [active, setActive] = useState(0);
  const [follow, setFollow] = useState(true);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [draftSpeaker, setDraftSpeaker] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  // n°1: the line of the doubt shown last, to go to the next one.
  const [doubtLine, setDoubtLine] = useState(-1);
  const panel = useRef<HTMLDivElement>(null);
  const doubtful = useMemo(() => lines.flatMap((line, index) => line.doubts?.length ? [index] : []), [lines]);
  const doubtWords = useMemo(() => lines.reduce((total, line) => total + (line.doubts?.length ?? 0), 0), [lines]);
  const reading = paragraphs && !onEdit;
  const groups = useMemo(() => reading ? groupParagraphs(lines) : [], [reading, lines]);
  // The page passes a new seek function at each render (each playback update): keep the paragraphs' one stable.
  const seekRef = useRef(onSeek);
  seekRef.current = onSeek;
  const seekLine = useCallback((line: TranscriptLine) => seekRef.current?.(line), []);

  function nextDoubt() {
    if (!doubtful.length) return;
    const next = doubtful.find(index => index > doubtLine) ?? doubtful[0];
    setDoubtLine(next);
    setFollow(false);
    const container = panel.current;
    const row = container?.querySelector<HTMLElement>(`[data-line="${next}"]`);
    if (container && row) scrollToRow(container, row);
  }

  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(query), DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [query]);

  const { matches, truncated } = useMemo(() => findMatches(lines, debounced), [lines, debounced]);
  const byLine = useMemo(() => {
    const grouped = new Map<number, Hit[]>();
    matches.forEach((match, index) => grouped.set(match.line, [...(grouped.get(match.line) || []), { match, index }]));
    return grouped;
  }, [matches]);
  const searching = debounced.trim().length >= MIN_QUERY;

  useEffect(() => { setActive(0); }, [debounced]);
  useEffect(() => {
    panel.current?.querySelector(`[data-match="${active}"]`)?.scrollIntoView({ block: "center" });
  }, [active, matches]);

  // Follow playback inside the panel only: the page itself must not jump.
  useEffect(() => {
    const container = panel.current;
    if (!follow || searching || editing || playing < 0 || !container) return;
    const row = container.querySelector<HTMLElement>(`[data-line="${playing}"]`);
    if (row) scrollToRow(container, row);
  }, [playing, follow, searching, editing]);

  function move(step: number) {
    if (matches.length) setActive(current => (current + step + matches.length) % matches.length);
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Enter") { event.preventDefault(); move(event.shiftKey ? -1 : 1); }
    if (event.key === "Escape") { event.preventDefault(); onQueryChange(""); }
  }

  async function save(line: TranscriptLine) {
    if (!onEdit || !draft.trim()) return;
    setSaving(true);
    try { await onEdit(line, draft.trim(), draftSpeaker); setEditing(null); }
    finally { setSaving(false); }
  }

  const counter = !searching ? "" : matches.length ? `${active + 1} / ${matches.length}${truncated ? "+" : ""}` : `Aucun résultat pour « ${debounced.trim()} »`;

  return <div className="transcript">
    <div className="search-bar">
      <input type="search" value={query} onChange={event => onQueryChange(event.target.value)} onKeyDown={onKeyDown} placeholder="Rechercher dans le texte…" aria-label={`Rechercher dans ${label}`} disabled={!lines.length} />
      <span className="search-count mono" aria-live="polite">{counter}</span>
      <button type="button" className="icon-btn" onClick={() => move(-1)} disabled={!matches.length} aria-label="Résultat précédent">↑</button>
      <button type="button" className="icon-btn" onClick={() => move(1)} disabled={!matches.length} aria-label="Résultat suivant">↓</button>
      {!!doubtful.length && <button type="button" className="btn small doubt-next" onClick={nextDoubt} title="Mots dont la transcription est incertaine : à vérifier en premier">Prochain doute <span className="mono">{doubtful.indexOf(doubtLine) + 1 || "–"}/{doubtful.length}</span></button>}
      {!!doubtWords && <span className="field-hint doubt-count">{doubtWords} mot{doubtWords > 1 ? "s" : ""} incertain{doubtWords > 1 ? "s" : ""}</span>}
      {playing >= 0 && <label className="checkbox follow-toggle"><input type="checkbox" checked={follow} onChange={event => setFollow(event.target.checked)} /><span>Suivre la lecture</span></label>}
    </div>
    {toolbar}
    <div className={`content-panel transcript-lines${reading ? " reading" : ""}`} ref={panel}>
      {!lines.length ? empty : reading ? groups.map(({ first, last }) => {
        const within = (index: number) => index >= first && index <= last ? index : -1;
        const activeLine = matches[active]?.line ?? -1;
        return <ReadingParagraph key={lines[first].key} lines={lines} first={first} last={last}
          playing={within(playing)} doubtLine={within(doubtLine)} byLine={byLine}
          active={within(activeLine) >= 0 ? active : -1} linked={linked} onSeek={onSeek ? seekLine : undefined} />;
      }) : lines.map((line, lineIndex) => {
        if (editing === line.key) {
          return <form className="line-edit" key={line.key} data-line={lineIndex} onSubmit={event => { event.preventDefault(); void save(line); }}>
            {line.time && <span className="line-time mono">{line.time}</span>}
            {!!speakers.length && <select className="line-speaker-select" value={draftSpeaker ?? ""} onChange={event => setDraftSpeaker(event.target.value ? Number(event.target.value) : null)} aria-label="Intervenant de cette ligne"><option value="">Aucun intervenant</option>{speakers.map(speaker => <option key={speaker.id} value={speaker.id}>{speaker.label}</option>)}</select>}
            <textarea value={draft} onChange={event => setDraft(event.target.value)} maxLength={2000} rows={2} autoFocus aria-label={`Corriger la ligne ${line.time || lineIndex + 1}`} onKeyDown={event => { if (event.key === "Escape") setEditing(null); if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void save(line); } }} />
            <div className="row"><button className="btn primary" disabled={saving || !draft.trim()}>{saving ? "…" : "Enregistrer"}</button><button type="button" className="btn" onClick={() => setEditing(null)} disabled={saving}>Annuler</button></div>
          </form>;
        }
        return <p key={line.key} data-line={lineIndex} className={[lineIndex === playing ? "playing" : "", lineIndex === doubtLine ? "doubt-focus" : ""].filter(Boolean).join(" ") || undefined}>
          {line.time && (onSeek && line.start !== undefined
            ? <button type="button" className="line-time mono seek" onClick={() => onSeek(line)} title="Lire à partir d'ici">{line.time}</button>
            : <span className="line-time mono">{line.time}</span>)}
          <span className="line-text">{line.speaker && line.speaker !== lines[lineIndex - 1]?.speaker && <b className="line-speaker" style={{ color: line.color }}>{line.speaker}</b>}{lineContent(line, byLine.get(lineIndex), active, linked?.[lineIndex])}</span>
          {onEdit && <button type="button" className="icon-btn line-edit-btn" aria-label={`Corriger la ligne ${line.time || lineIndex + 1}`} onClick={() => { setEditing(line.key); setDraft(line.text); setDraftSpeaker(line.speakerId ?? null); }}><Icon name="edit" size={13}/></button>}
        </p>;
      })}
    </div>
  </div>;
}
