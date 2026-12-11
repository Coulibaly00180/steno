// « @ » in the library question box (feuille de route n° 4, phase 5, lot C): the question is limited to
// some videos, a tag, a series or a person. Picks add up: the scope is every video of any of them.
// Tested by frontend-tests: node --experimental-strip-types --test tests/mentions.test.mjs

export type ScopeKind = "video" | "tag" | "series" | "person";
export type ScopeItem = { kind: ScopeKind; key: string; label: string; videoIds: string[] };

/** What follows « @ » stops being a mention past this length (a pasted e-mail, a stray « @ »). */
export const MENTION_MAX_CHARS = 40;
export const SUGGESTIONS_PER_KIND = 4;
/** A library question reads at most this many videos (LibraryQuestion.video_ids on the server). */
export const SCOPE_MAX_VIDEOS = 500;

export const KIND_LABELS: Record<ScopeKind, string> = { video: "Vidéos", tag: "Tags", series: "Séries", person: "Personnes" };

/** The mention being typed just before the caret: « @ » at the start or after a space, then up to
 * MENTION_MAX_CHARS characters on the same line. Null when the caret is not in one (an e-mail address included). */
export function mentionAt(text: string, caret: number): { start: number; query: string } | null {
  const before = text.slice(0, caret);
  const start = before.lastIndexOf("@");
  if (start < 0 || (start > 0 && !/\s/.test(before[start - 1]))) return null;
  const query = before.slice(start + 1);
  if (query.length > MENTION_MAX_CHARS || /[\n@]/.test(query) || /^\s/.test(query)) return null;
  return { start, query };
}

/** Lower case, accents dropped: « eric » finds « Éric ». */
export function fold(value: string): string {
  return value.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

/** The items whose label holds the query: those where a word starts with it first, then the rest,
 * each group in its given order. */
export function matching<T>(items: T[], query: string, label: (item: T) => string, limit = SUGGESTIONS_PER_KIND): T[] {
  const wanted = fold(query.trim());
  const starts: T[] = [], inside: T[] = [];
  for (const item of items) {
    const name = fold(label(item));
    const at = name.indexOf(wanted);
    if (at < 0) continue;
    (at === 0 || /[\s\-'’(«"]/.test(name[at - 1]) ? starts : inside).push(item);
  }
  return [...starts, ...inside].slice(0, limit);
}

/** The question once a suggestion is picked: « @que » becomes the label, followed by a space. */
export function applyMention(text: string, mention: { start: number; query: string }, label: string): { text: string; caret: number } {
  const end = mention.start + 1 + mention.query.length;
  const after = text.slice(end);
  const inserted = /^\s/.test(after) ? label : `${label} `;
  return { text: text.slice(0, mention.start) + inserted + after, caret: mention.start + inserted.length };
}

/** Every video of the picked items, each once, in the order picked; at most SCOPE_MAX_VIDEOS. */
export function scopeVideoIds(items: ScopeItem[]): { ids: string[]; truncated: boolean } {
  const ids = [...new Set(items.flatMap(item => item.videoIds))];
  return { ids: ids.slice(0, SCOPE_MAX_VIDEOS), truncated: ids.length > SCOPE_MAX_VIDEOS };
}

/** The scope as the conversation keeps it (at most 200 characters on the server). */
export function scopeDescription(items: ScopeItem[]): string {
  const parts = items.map(item => item.kind === "video" ? `« ${item.label} »`
    : item.kind === "tag" ? `tag « ${item.label} »`
    : item.kind === "series" ? `série « ${item.label} »`
    : `vidéos citant « ${item.label} »`);
  const text = parts.join(" ou ");
  return text.length > 200 ? `${text.slice(0, 199)}…` : text;
}
