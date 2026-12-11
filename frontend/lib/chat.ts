import { API, api, responseError } from "./api";

export type ChatMessage = { id: string; video_id: string; role: "user" | "assistant"; content: string; interrupted?: boolean; feedback?: number | null; created_at: string };
import type { Source } from "./citations";

export type { Source };
export type SourcesEvent = { conversation_id: string; sources: Source[]; searched: number; skipped: number };
export type Conversation = { id: string; title: string; scope: string | null; video_count: number; created_at: string; updated_at: string; flagged?: boolean };
export type ConversationMessage = { id: string; role: "user" | "assistant"; content: string; sources: Source[]; interrupted: boolean; feedback?: number | null; created_at: string };
export type ConversationDetail = Conversation & { video_ids: string[]; messages: ConversationMessage[] };

/** The model failed mid-answer; `saved` tells whether what was written so far was kept. */
export class ChatError extends Error {
  saved: boolean;
  constructor(message: string, saved: boolean) { super(message); this.saved = saved; }
}

/** POST a JSON body and read the Server-Sent Events of the answer (EventSource only does GET). */
async function postEvents(path: string, body: unknown, onEvent: (event: string, data: any) => boolean | void, signal?: AbortSignal) {
  const response = await fetch(`${API}${path}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal,
  });
  if (!response.ok) throw await responseError(response);
  if (!response.body) throw new Error("Réponse vide du serveur");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let end: number;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let event = "message", data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (!data) continue;
      const payload = JSON.parse(data);
      if (event === "error") throw new ChatError(payload.detail || "Assistant indisponible", !!payload.saved);
      // true: the answer is complete.
      if (onEvent(event, payload)) return;
    }
  }
  // The connection dropped: the server keeps what it had written.
  throw new ChatError("La réponse a été interrompue avant sa fin.", true);
}

/**
 * Ask a question on one video and receive the answer as it is written (n°16).
 * Events: `delta` pieces, then `done` with both saved messages.
 */
export function streamChat(videoId: string, question: string, onDelta: (text: string) => void, signal?: AbortSignal): Promise<ChatMessage[]> {
  return videoAnswer(`/videos/${videoId}/chat/stream`, { question }, onDelta, signal);
}

/** A new answer to the latest question (feuille de route n° 4, phase 5, lot C); it replaces the previous one once written. */
export function streamRegenerate(videoId: string, messageId: string, onDelta: (text: string) => void, signal?: AbortSignal): Promise<ChatMessage[]> {
  return videoAnswer(`/videos/${videoId}/chat/messages/${messageId}/regenerate`, {}, onDelta, signal);
}

async function videoAnswer(path: string, body: unknown, onDelta: (text: string) => void, signal?: AbortSignal): Promise<ChatMessage[]> {
  let saved: ChatMessage[] = [];
  await postEvents(path, body, (event, data) => {
    if (event === "delta") onDelta(data.text);
    else if (event === "done") { saved = data.messages; return true; }
  }, signal);
  return saved;
}

/** A question on several videos (n°19): numbered sources first, then the answer. The conversation is kept by the server. */
export function streamLibraryChat(
  body: { question: string; video_ids?: string[]; conversation_id?: string | null; scope?: string | null },
  onSources: (event: SourcesEvent) => void, onDelta: (text: string) => void, signal?: AbortSignal,
): Promise<{ answer: string; messageId: string | null }> {
  return libraryAnswer("/library/chat/stream", body, onSources, onDelta, signal);
}

/** A new answer to a conversation's latest question, its passages searched again (feuille de route n° 4, phase 5, lot C). */
export function streamLibraryRegenerate(
  messageId: string, onSources: (event: SourcesEvent) => void, onDelta: (text: string) => void, signal?: AbortSignal,
): Promise<{ answer: string; messageId: string | null }> {
  return libraryAnswer(`/library/messages/${messageId}/regenerate`, {}, onSources, onDelta, signal);
}

async function libraryAnswer(
  path: string, body: unknown, onSources: (event: SourcesEvent) => void, onDelta: (text: string) => void, signal?: AbortSignal,
): Promise<{ answer: string; messageId: string | null }> {
  let answer = "", messageId: string | null = null;
  await postEvents(path, body, (event, data) => {
    if (event === "sources") onSources(data);
    else if (event === "delta") onDelta(data.text);
    else if (event === "done") { answer = data.answer; messageId = data.message_id ?? null; return true; }
  }, signal);
  return { answer, messageId };
}

/** n°18: thumbs on an answer; null removes the rating. */
export function rateAnswer(path: string, value: number | null) {
  return api<{ feedback: number | null }>(path, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ value }) });
}
