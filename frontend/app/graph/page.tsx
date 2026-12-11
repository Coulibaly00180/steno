"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, formatDuration } from "../../lib/api";
import { Icon } from "../../components/Icons";
import LibraryGraph, { displayTitle, seriesColor, type GraphData, type GraphNode } from "../../components/LibraryGraph";

type TagCount = { name: string; count: number };
type Series = { id: string; name: string };
type Filters = { period: string; tag: string; series: string; reasons: string[]; center: string; depth: string };

const periodOptions = [
  { value: "", label: "Toutes les dates" }, { value: "7", label: "7 derniers jours" },
  { value: "30", label: "30 derniers jours" }, { value: "365", label: "12 derniers mois" },
];
/** The kinds of links, in the order of the API (relations.REASON_KINDS). */
const reasonOptions = [
  { value: "person", label: "Personnes", link: "Mêmes personnes" },
  { value: "organization", label: "Organisations", link: "Mêmes organisations" },
  { value: "place", label: "Lieux", link: "Mêmes lieux" },
  { value: "topic", label: "Sujet", link: "Même sujet" },
  { value: "series", label: "Série", link: "Même série" },
];
const depthOptions = [{ value: "1", label: "Voisines directes" }, { value: "2", label: "Jusqu'à 2 liens" }, { value: "3", label: "Jusqu'à 3 liens" }];
const EMPTY: Filters = { period: "", tag: "", series: "", reasons: [], center: "", depth: "2" };
const MOST_LINKED = 8;

function toQuery(filters: Filters): string {
  const params = new URLSearchParams();
  if (filters.period) params.set("period", filters.period);
  if (filters.tag) params.set("tag", filters.tag);
  if (filters.series) params.set("series", filters.series);
  if (filters.reasons.length) params.set("reasons", filters.reasons.join(","));
  if (filters.center) { params.set("center", filters.center); if (filters.depth !== EMPTY.depth) params.set("depth", filters.depth); }
  return params.toString();
}

function fromQuery(query: string): Filters {
  const params = new URLSearchParams(query);
  const known = new Set(reasonOptions.map(option => option.value));
  return {
    period: params.get("period") ?? "", tag: params.get("tag") ?? "", series: params.get("series") ?? "",
    reasons: (params.get("reasons") ?? "").split(",").filter(value => known.has(value)),
    center: params.get("center") ?? "", depth: ["1", "2", "3"].includes(params.get("depth") ?? "") ? params.get("depth")! : EMPTY.depth,
  };
}

/** Feuille de route n° 4, phase 2 (lot B): the library as a graph of related videos. */
export default function GraphPage() {
  const [filters, setFilters] = useState<Filters>(EMPTY);
  const [ready, setReady] = useState(false);
  const [data, setData] = useState<GraphData | null>(null);
  const [error, setError] = useState("");
  const [tags, setTags] = useState<TagCount[]>([]);
  const [seriesList, setSeriesList] = useState<Series[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const { period, tag, series, reasons, center, depth } = filters;
  const set = (patch: Partial<Filters>) => setFilters(current => ({ ...current, ...patch }));

  // The address may carry filters: « Voir dans le graphe » from a video, a reload, a shared link.
  useEffect(() => { setFilters(fromQuery(window.location.search)); setReady(true); }, []);
  const uiQuery = useMemo(() => toQuery(filters), [filters]);
  useEffect(() => { if (ready) window.history.replaceState(null, "", uiQuery ? `/graph?${uiQuery}` : "/graph"); }, [uiQuery, ready]);

  const query = useMemo(() => {
    const params = new URLSearchParams();
    if (tag) params.set("tag", tag);
    if (series) params.set("series", series);
    if (reasons.length) params.set("reasons", reasons.join(","));
    if (center) { params.set("center", center); params.set("depth", depth); }
    // Computed when the filter changes, not on every refresh: the graph stays stable.
    if (period) params.set("created_after", new Date(Date.now() - Number(period) * 86_400_000).toISOString());
    return params.toString();
  }, [period, tag, series, reasons, center, depth]);

  const load = useCallback(async () => {
    performance.clearMarks("graph-request");
    performance.mark("graph-request");
    try {
      const result = await api<GraphData>(`/library/graph${query ? `?${query}` : ""}`);
      setData(result); setError("");
      setSelected(current => current && result.nodes.some(node => node.id === current) ? current : result.center);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }, [query]);
  useEffect(() => { if (ready) void load(); }, [load, ready]);

  const loadLists = useCallback(() => {
    api<TagCount[]>("/tags").then(setTags).catch(() => { /* the tag filter is optional */ });
    api<Series[]>("/series").then(setSeriesList).catch(() => { /* the series filter is optional */ });
  }, []);
  useEffect(() => { loadLists(); }, [loadLists]);

  // Time from the request to the first drawing (roadmap criterion: under 2 s for 1 000 videos).
  const measure = useCallback(() => {
    performance.clearMeasures("graph-first-render");
    performance.measure("graph-first-render", "graph-request");
  }, []);

  const nodes = useMemo(() => new Map((data?.nodes ?? []).map(node => [node.id, node])), [data]);
  const seriesIndex = useMemo(() => new Map((data?.series ?? []).map((item, index) => [item.id, index])), [data]);
  const centerNode = center ? nodes.get(center) : undefined;
  const filtered = !!uiQuery;
  const count = data?.nodes.length ?? 0;
  const links = data?.edges.length ?? 0;

  function toggleReason(value: string) {
    set({ reasons: reasons.includes(value) ? reasons.filter(item => item !== value) : reasonOptions.map(option => option.value).filter(item => item === value || reasons.includes(item)) });
  }

  return <div className="page wide">
    <header className="page-header"><h1>Graphe</h1><p>Vos vidéos reliées par les personnes, les organisations, les lieux et les sujets qu&apos;elles partagent. Survolez une vidéo pour voir ses voisines, cliquez pour la choisir.</p></header>
    <div className="entity-filters graph-filters">
      <select value={period} onChange={event => set({ period: event.target.value })} aria-label="Filtrer par date d'import">{periodOptions.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}</select>
      <select value={tag} onChange={event => set({ tag: event.target.value })} aria-label="Filtrer par tag" disabled={!tags.length && !tag}><option value="">{tags.length || tag ? "Tous les tags" : "Aucun tag"}</option>{tag && !tags.some(item => item.name === tag) && <option value={tag}>{tag}</option>}{tags.map(item => <option key={item.name} value={item.name}>{item.name} ({item.count})</option>)}</select>
      <select value={series} onChange={event => set({ series: event.target.value })} aria-label="Filtrer par série" disabled={!seriesList.length && !series}><option value="">{seriesList.length || series ? "Toutes les séries" : "Aucune série"}</option>{series && !seriesList.some(item => item.id === series) && <option value={series}>Série choisie</option>}{seriesList.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
      {center && <select value={depth} onChange={event => set({ depth: event.target.value })} aria-label="Profondeur autour de la vidéo">{depthOptions.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}</select>}
      <span className="field-label">Liens par</span>
      {reasonOptions.map(option => <label className="checkbox" key={option.value}><input type="checkbox" checked={reasons.includes(option.value)} onChange={() => toggleReason(option.value)} /><span>{option.label}</span></label>)}
    </div>
    {center && <div className="active-filter">
      <span>Autour de {centerNode ? <Link className="text-link" href={`/videos/${center}`}>{displayTitle(centerNode.title)}</Link> : "cette vidéo"}</span>
      <button type="button" className="icon-btn" aria-label="Retirer ce filtre" onClick={() => set({ center: "" })}><Icon name="close" size={12}/></button>
    </div>}
    {error && <div className="error">{error}</div>}
    <div className="section-heading"><h2 className="section-title">{data === null ? "Chargement…" : `${count} vidéo${count > 1 ? "s" : ""}, ${links} lien${links > 1 ? "s" : ""}`}</h2><div className="row">
      {filtered && <button className="btn" onClick={() => setFilters(EMPTY)}>Effacer les filtres</button>}
      <button className="btn" onClick={() => { void load(); loadLists(); }}>Actualiser</button>
    </div></div>
    {data?.truncated && <p className="field-hint">Les {count} vidéos les plus reliées sur {data.total} : choisissez une période, un tag ou une série pour voir les autres.</p>}
    {data !== null && !count && <div className="empty-state">{filtered ? "Aucune analyse terminée ne correspond à ces critères." : "Aucune analyse terminée pour le moment."}</div>}
    {data !== null && !!count && !links && <div className="empty-state">Aucun lien entre ces vidéos pour le moment. Ils apparaissent quand plusieurs vidéos citent les mêmes personnes, organisations ou lieux, ou parlent du même sujet.</div>}
    {data !== null && !!links && <>
      <div className="graph-layout">
        <LibraryGraph data={data} selected={selected} onSelect={setSelected} onRendered={measure} />
        <aside className="card graph-side" aria-live="polite">
          {selected && nodes.get(selected)
            ? <SelectedVideo node={nodes.get(selected)!} data={data} nodes={nodes} seriesName={id => seriesList.find(item => item.id === id)?.name ?? data.series.find(item => item.id === id)?.name}
                onSelect={setSelected} onCenter={id => set({ center: id })} onTag={name => set({ tag: name })} centered={center === selected} />
            : <MostLinked nodes={data.nodes} onSelect={setSelected} />}
        </aside>
      </div>
      {!!data.series.length && <div className="graph-legend" aria-label="Séries">
        {data.series.map(item => <span key={item.id}><i className="speaker-dot" style={{ background: seriesColor(seriesIndex.get(item.id) ?? 0) }} aria-hidden="true" />{item.name}</span>)}
        <span><i className="speaker-dot graph-no-series" aria-hidden="true" />Sans série</span>
      </div>}
    </>}
  </div>;
}

function MostLinked({ nodes, onSelect }: { nodes: GraphNode[]; onSelect: (id: string) => void }) {
  const top = [...nodes].sort((a, b) => b.degree - a.degree).slice(0, MOST_LINKED).filter(node => node.degree > 0);
  return <>
    <h2>Les plus reliées</h2>
    <ul className="graph-side-list">{top.map(node => <li key={node.id}>
      <button type="button" className="link-button text-link" onClick={() => onSelect(node.id)}>{displayTitle(node.title)}</button>
      <span className="field-hint">{node.degree} lien{node.degree > 1 ? "s" : ""}</span>
    </li>)}</ul>
  </>;
}

function SelectedVideo({ node, data, nodes, seriesName, onSelect, onCenter, onTag, centered }: {
  node: GraphNode; data: GraphData; nodes: Map<string, GraphNode>; seriesName: (id: string) => string | undefined;
  onSelect: (id: string) => void; onCenter: (id: string) => void; onTag: (name: string) => void; centered: boolean;
}) {
  const neighbours = data.edges
    .filter(edge => edge.source === node.id || edge.target === node.id)
    .map(edge => ({ edge, other: nodes.get(edge.source === node.id ? edge.target : edge.source) }))
    .filter((item): item is { edge: typeof item.edge; other: GraphNode } => !!item.other)
    .sort((a, b) => b.edge.score - a.edge.score);
  const labels = new Map(reasonOptions.map(option => [option.value, option.link]));
  return <>
    <h2>{displayTitle(node.title)}</h2>
    <p className="field-hint">
      {new Date(node.created_at).toLocaleDateString("fr-FR")}{node.duration_seconds ? ` · ${formatDuration(node.duration_seconds).replace(/^00:/, "")}` : ""}
      {node.series_id && seriesName(node.series_id) ? ` · ${seriesName(node.series_id)}` : ""}
    </p>
    {!!node.tags.length && <div className="row graph-tags">{node.tags.map(name => <button type="button" className="tag-chip" key={name} onClick={() => onTag(name)} title={`Filtrer sur « ${name} »`}>{name}</button>)}</div>}
    <div className="row graph-actions">
      <Link className="btn small primary" href={`/videos/${node.id}`}>Ouvrir la vidéo</Link>
      {!centered && <button type="button" className="btn small" onClick={() => onCenter(node.id)}>Centrer ici</button>}
    </div>
    <h3 className="field-label">{neighbours.length ? `Reliée à ${neighbours.length} vidéo${neighbours.length > 1 ? "s" : ""}` : "Aucune vidéo reliée dans ce graphe"}</h3>
    <ul className="graph-side-list">{neighbours.map(({ edge, other }) => <li key={other.id}>
      <button type="button" className="link-button text-link" onClick={() => onSelect(other.id)}>{displayTitle(other.title)}</button>
      {!!edge.reasons.length && <span className="field-hint">{edge.reasons.map(kind => labels.get(kind) ?? kind).join(" · ")}</span>}
    </li>)}</ul>
  </>;
}
