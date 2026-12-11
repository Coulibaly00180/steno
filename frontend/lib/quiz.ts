// Quiz questions and their spaced review (feuille de route n° 4, phase 3) — mirror of backend/app/review.py.
import { api } from "./api";

// Lot C: the export for Anki (backend/app/anki.py), read by its text import.
export const ANKI_HINT = "Les questions pour Anki (2.1.54 ou plus récent) : Fichier › Importer. Importer à nouveau met à jour les cartes, sans doublon.";

export type Stage = "new" | "learning" | "practiced" | "confident" | "mastered";
export type Question = {
  id: string; kind: "qcm" | "vrai_faux" | "carte"; question: string; choices: string[]; answer: string;
  excerpt: string; start_seconds: number; end_seconds: number; stage: Stage; due_at: string | null;
};
export type AnswerResult = { counted: boolean; correct: boolean; stage: Stage; due_at: string | null };

// The stages, by correct answers in a row: none yet, 0 (last one wrong), 1-2, 3-4, 5 and more.
export const stages: { value: Stage; one: string; many: string }[] = [
  { value: "new", one: "nouvelle", many: "nouvelles" },
  { value: "learning", one: "à revoir", many: "à revoir" },
  { value: "practiced", one: "pratiquée", many: "pratiquées" },
  { value: "confident", one: "solide", many: "solides" },
  { value: "mastered", one: "maîtrisée", many: "maîtrisées" },
];

/** The end of the reader's day: what is due by then is due today, whatever the time zone of the server. */
export function endOfToday(): string {
  const end = new Date();
  end.setHours(23, 59, 59, 999);
  return end.toISOString();
}

/** Counted for the review only when the question is due; answering again the same day is practice. */
export function sendAnswer(videoId: string, question: Question, answer: { choice?: string; known?: boolean }) {
  return api<AnswerResult>(`/videos/${videoId}/quiz/${question.id}/answer`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...answer, until: endOfToday() }),
  });
}

/** « demain », « dans 7 jours », « le 12 mars » — counted in the reader's days. */
export function nextReview(dueAt: string): string {
  const day = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const days = Math.round((day(new Date(dueAt)) - day(new Date())) / 86_400_000);
  if (days <= 0) return "aujourd'hui";
  if (days === 1) return "demain";
  if (days <= 31) return `dans ${days} jours`;
  return `le ${new Date(dueAt).toLocaleDateString("fr-FR", { day: "numeric", month: "long" })}`;
}
