"use client";

import { useEffect, useRef } from "react";

export type GraphNode = {
  id: string; title: string; created_at: string; duration_seconds: number | null;
  series_id: string | null; tags: string[]; degree: number; distance: number | null;
};
export type GraphEdge = { source: string; target: string; score: number; reasons: string[] };
export type GraphData = {
  nodes: GraphNode[]; edges: GraphEdge[]; series: { id: string; name: string }[];
  total: number; truncated: boolean; center: string | null;
};

const SERIES_COLORS = 8;
/** The layout runs in a web worker: longer for a larger graph, never more than this. */
const MAX_LAYOUT_MS = 8000;

type Palette = { series: string[]; other: string; edge: string; accent: string; text: string; surface: string };

/** WebGL needs resolved colours: the theme's custom properties, read again when the theme changes. */
function readPalette(): Palette {
  const style = getComputedStyle(document.documentElement);
  const value = (name: string) => style.getPropertyValue(name).trim();
  return {
    series: Array.from({ length: SERIES_COLORS }, (_, index) => value(`--speaker-${index + 1}`)),
    other: value("--text-3"), edge: value("--border-strong"), accent: value("--accent"),
    text: value("--text"), surface: value("--surface"),
  };
}

/** The series' colour: the same palette as the speakers, in the order of the series list. */
export function seriesColor(index: number) {
  return `var(--speaker-${(index % SERIES_COLORS) + 1})`;
}

export function displayTitle(title: string) {
  return title.replace(/\.[a-z0-9]{2,4}$/i, "");
}

/**
 * Feuille de route n° 4, phase 2 (lot B): the library's related videos, drawn with sigma (WebGL).
 * Hovering a video shows its neighbours; a click selects it (onSelect), a click elsewhere clears it.
 */
export default function LibraryGraph({ data, selected, onSelect, onRendered }: {
  data: GraphData; selected: string | null; onSelect: (id: string | null) => void; onRendered?: () => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const selectedRef = useRef(selected);
  const refresh = useRef<() => void>(() => {});
  const select = useRef(onSelect);
  const rendered = useRef(onRendered);
  select.current = onSelect;
  rendered.current = onRendered;

  useEffect(() => { selectedRef.current = selected; refresh.current(); }, [selected]);

  useEffect(() => {
    let cancelled = false;
    let cleanup = () => {};
    // Loaded in the browser only: sigma needs WebGL and the window.
    void Promise.all([
      import("graphology"), import("sigma"), import("graphology-layout-forceatlas2"), import("graphology-layout-forceatlas2/worker"),
    ]).then(([{ UndirectedGraph }, { default: Sigma }, { default: forceAtlas2 }, { default: FA2Layout }]) => {
      if (cancelled || !container.current) return;
      const seriesIndex = new Map(data.series.map((series, index) => [series.id, index]));
      const graph = new UndirectedGraph();
      const golden = Math.PI * (3 - Math.sqrt(5));
      data.nodes.forEach((node, index) => {
        // A spiral to start from (around the centre video when there is one); the layout does the rest.
        const radius = node.distance !== null ? node.distance * 10 + Math.sqrt(index) : Math.sqrt(index) * 3;
        graph.addNode(node.id, {
          x: radius * Math.cos(index * golden), y: radius * Math.sin(index * golden),
          size: Math.min(16, 4 + Math.sqrt(node.degree) * 2.2) + (node.id === data.center ? 4 : 0),
          label: displayTitle(node.title), colorIndex: node.series_id ? seriesIndex.get(node.series_id) ?? -1 : -1,
        });
      });
      for (const edge of data.edges) {
        if (graph.hasNode(edge.source) && graph.hasNode(edge.target) && !graph.hasEdge(edge.source, edge.target)) {
          graph.addEdge(edge.source, edge.target, { weight: edge.score, size: 0.5 + edge.score * 3 });
        }
      }

      let palette = readPalette();
      let hovered: string | null = null;
      const focus = () => hovered ?? selectedRef.current;
      const near = (node: string, center: string) => node === center || graph.areNeighbors(node, center);

      const renderer = new Sigma(graph, container.current, {
        settings: { labelRenderedSizeThreshold: 9, hideEdgesOnMove: data.edges.length > 3000 },
        nodeReducer: (key, _display, attributes) => {
          const index = attributes.colorIndex as number;
          const center = focus();
          const dimmed = center !== null && graph.hasNode(center) && !near(key, center);
          return {
            color: index >= 0 ? palette.series[index % SERIES_COLORS] : palette.other,
            labelColor: palette.text, backdropColor: palette.surface, cursor: "pointer",
            opacity: dimmed ? 0.15 : 1,
            labelVisibility: dimmed ? "hidden" : center !== null && near(key, center) ? "visible" : "auto",
            zIndex: dimmed ? 0 : 1,
          };
        },
        edgeReducer: (key, _display, attributes) => {
          const center = focus();
          if (center === null || !graph.hasNode(center)) return { color: palette.edge };
          const touches = graph.hasExtremity(key, center);
          return { color: touches ? palette.accent : palette.edge, opacity: touches ? 1 : 0.1, size: touches ? (attributes.size as number) + 1 : attributes.size as number };
        },
      });
      const redraw = () => renderer.refresh({ skipIndexation: true });
      refresh.current = redraw;

      renderer.on("enterNode", ({ node }) => { hovered = node; redraw(); });
      renderer.on("leaveNode", () => { hovered = null; redraw(); });
      renderer.on("clickNode", ({ node }) => select.current(node));
      renderer.on("clickStage", () => select.current(null));
      renderer.once("afterRender", () => rendered.current?.());

      const theme = new MutationObserver(() => { palette = readPalette(); redraw(); });
      theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

      let layout: { kill(): void; stop(): void } | null = null;
      let timer = 0;
      if (graph.size) {
        const running = new FA2Layout(graph, { settings: { ...forceAtlas2.inferSettings(graph), barnesHutOptimize: graph.order > 300 }, getEdgeWeight: "weight" });
        running.start();
        layout = running;
        timer = window.setTimeout(() => running.stop(), Math.min(MAX_LAYOUT_MS, 1500 + graph.order * 5));
      }
      cleanup = () => {
        window.clearTimeout(timer);
        layout?.kill();
        theme.disconnect();
        refresh.current = () => {};
        renderer.kill();
      };
    });
    return () => { cancelled = true; cleanup(); };
  }, [data]);

  return <div ref={container} className="graph-canvas" role="img" aria-label={`Graphe de ${data.nodes.length} vidéos et ${data.edges.length} liens`} />;
}
