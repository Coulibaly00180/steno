"use client";

import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { api, formatDuration } from "../lib/api";
import { GROUP_LABELS, MIN_QUERY_CHARS, PEOPLE_LIMIT, SEARCH_DELAY_MS, SEARCH_LIMIT, isShortcut, quickResults,
  type FoundPerson, type FoundVideo, type QuickResult } from "../lib/quickSearch";
import { Icon } from "./Icons";
import { Highlighted } from "./VideoTable";

const KINDS: QuickResult["kind"][] = ["video", "person", "passage"];

/** Ctrl+K from any page (feuille de route n° 4, phase 5, lot E): videos by title, people, and passages of the
 * transcripts, the library's own search. Also opened by the sidebar's « Rechercher » button. */
export default function QuickSearch() {
  const router = useRouter();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<{ query: string; videos: FoundVideo[]; people: FoundPerson[] } | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  // Where the focus goes back when the search closes.
  const before = useRef<HTMLElement | null>(null);

  const show = useCallback(() => {
    if (!open) before.current = document.activeElement as HTMLElement | null;
    setOpen(true);
    requestAnimationFrame(() => input.current?.select());
  }, [open]);

  const close = useCallback(() => {
    setOpen(false);
    before.current?.focus?.();
  }, []);

  useEffect(() => {
    function onKey(event: globalThis.KeyboardEvent) {
      if (isShortcut(event)) { event.preventDefault(); show(); }
    }
    function onOpen() { show(); }
    window.addEventListener("keydown", onKey);
    window.addEventListener("steno:quick-search", onOpen);
    return () => { window.removeEventListener("keydown", onKey); window.removeEventListener("steno:quick-search", onOpen); };
  }, [show]);

  // Another page: the search closes (its result was opened).
  useEffect(() => { setOpen(false); }, [pathname]);

  const wanted = query.trim();
  useEffect(() => {
    if (!open || wanted.length < MIN_QUERY_CHARS) { setLoading(false); setError(""); return; }
    const controller = new AbortController();
    setLoading(true);
    const timer = window.setTimeout(() => {
      const videos = new URLSearchParams({ q: wanted, limit: String(SEARCH_LIMIT) });
      const signal = controller.signal;
      const people = api<FoundPerson[]>(`/entities?${new URLSearchParams({ kind: "person", q: wanted })}`, { signal })
        .then(rows => rows.slice(0, PEOPLE_LIMIT)).catch(() => [] as FoundPerson[]);
      // The words search answers in milliseconds; the hybrid one waits for the embedding model, which Ollama
      // unloads after 5 idle minutes (2 to 2.6 s to load it again). The words come first, the meaning replaces them.
      let shown = false, complete = false;
      Promise.all([api<FoundVideo[]>(`/videos?${videos}&mode=exact`, { signal }), people]).then(([videoRows, personRows]) => {
        if (complete) return;
        shown = true;
        setFound({ query: wanted, videos: videoRows, people: personRows }); setError(""); setActive(0);
      }).catch(() => { /* the hybrid search below says what went wrong */ });
      Promise.all([api<FoundVideo[]>(`/videos?${videos}`, { signal }), people]).then(([videoRows, personRows]) => {
        complete = true;
        setFound({ query: wanted, videos: videoRows, people: personRows }); setError(""); setLoading(false);
        if (!shown) setActive(0);
      }).catch(reason => {
        if (signal.aborted) return;
        setLoading(false);
        // The words results stay when they came; otherwise the failure is said.
        if (!shown) setError(reason instanceof Error ? reason.message : String(reason));
      });
    }, SEARCH_DELAY_MS);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [open, wanted]);

  const results = found && wanted.length >= MIN_QUERY_CHARS ? quickResults(found.query, found.videos, found.people) : [];
  const current = Math.min(active, Math.max(results.length - 1, 0));

  function go(result: QuickResult) {
    setOpen(false);
    // A passage of the video already open only changes ?t=: the focus must not fall to the body.
    before.current?.focus?.();
    router.push(result.href);
  }

  function keyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") { event.preventDefault(); close(); return; }
    // The field is the dialog's only control: Tab stays in it rather than reaching the page behind.
    if (event.key === "Tab") { event.preventDefault(); return; }
    if (!results.length) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setActive((current + (event.key === "ArrowDown" ? 1 : results.length - 1)) % results.length);
    } else if (event.key === "Enter") {
      event.preventDefault(); go(results[current]);
    }
  }

  if (!open) return null;
  const listId = "quick-search-results";
  return <div className="modal-backdrop quick-search-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) close(); }}>
    <div className="modal quick-search" role="dialog" aria-modal="true" aria-label="Recherche rapide">
      <div className="quick-search-field">
        <Icon name="search" size={16} aria-hidden="true" />
        <input ref={input} value={query} onChange={event => setQuery(event.target.value)} onKeyDown={keyDown}
          placeholder="Rechercher une vidéo, une personne, un passage…" aria-label="Rechercher" maxLength={200} autoComplete="off" spellCheck={false}
          role="combobox" aria-autocomplete="list" aria-expanded={results.length > 0} aria-controls={results.length ? listId : undefined}
          aria-activedescendant={results.length ? `${listId}-${current}` : undefined} />
        {loading && <span className="field-hint" aria-hidden="true">Recherche…</span>}
      </div>
      {error && <div className="error" role="alert">{error}</div>}
      {!error && <div role="status" className="quick-search-status">
        {wanted.length < MIN_QUERY_CHARS
          ? <p className="field-hint">Titres de vidéos, personnes, et passages des transcriptions. Entrée ouvre le résultat choisi, Échap ferme.</p>
          : !loading && found && !results.length ? <p className="field-hint">Aucun résultat pour « {wanted} ».</p> : null}
      </div>}
      {results.length > 0 && <ul className="quick-search-results" id={listId} role="listbox" aria-label="Résultats">
        {KINDS.filter(kind => results.some(result => result.kind === kind)).map(kind => <li key={kind} role="presentation">
          <span className="quick-search-kind" aria-hidden="true">{GROUP_LABELS[kind]}</span>
          <ul role="group" aria-label={GROUP_LABELS[kind]}>{results.map((result, index) => result.kind === kind && <li
            key={`${result.kind}-${result.key}`} id={`${listId}-${index}`} role="option" aria-selected={index === current}
            className={index === current ? "active" : undefined}
            onMouseDown={event => { event.preventDefault(); go(result); }} onMouseEnter={() => setActive(index)}>
            {result.kind === "passage"
              ? <><span className="quick-search-line"><span className="mono">{formatDuration(result.seconds)}</span> <span>{result.label}</span>{result.source === "meaning" && <span className="pill" title="Passage proche du sujet cherché, sans les mots exacts">par le sens</span>}</span>
                <span className="quick-search-excerpt"><Highlighted text={result.text} ranges={result.ranges} /></span></>
              : <span className="quick-search-line"><span>{result.label}</span>{result.kind === "person" && <span className="muted">{result.videos} vidéo{result.videos > 1 ? "s" : ""}</span>}</span>}
          </li>)}</ul>
        </li>)}
      </ul>}
    </div>
  </div>;
}

/** Opens the quick search from a button (the sidebar). */
export function openQuickSearch() {
  window.dispatchEvent(new Event("steno:quick-search"));
}
