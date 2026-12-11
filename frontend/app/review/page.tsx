"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import QuizCard from "../../components/QuizCard";
import { Icon } from "../../components/Icons";
import { API, api, formatDuration } from "../../lib/api";
import { ANKI_HINT, endOfToday, nextReview, sendAnswer, stages, type Question, type Stage } from "../../lib/quiz";

type ReviewQuestion = Question & { video_id: string; video_title: string };
type Review = {
  questions: ReviewQuestion[]; due: number; week: number; stages: Record<Stage, number>; total: number; next_due_at: string | null;
};
const SESSION = 10;

/**
 * Feuille de route n° 4, phase 3, lot B: the quiz questions due today, from every video, the most
 * overdue first, ten at a time. Each one leads back to the passage that holds its answer.
 */
export default function ReviewPage() {
  const [review, setReview] = useState<Review | null>(null);
  // The questions of the session, kept as they were when it started.
  const [session, setSession] = useState<ReviewQuestion[] | null>(null);
  const [index, setIndex] = useState(0);
  const [score, setScore] = useState(0);
  // The next review of the question just answered, once the server has counted it.
  const [next, setNext] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  // The counts are being read again: « Continuer » waits for the questions still due.
  const [loading, setLoading] = useState(true);
  const stepped = useRef(false);
  // The questions answered right in this session, so that a reported one leaves the score.
  const right = useRef(new Set<string>());
  const scoreLine = useRef<HTMLParagraphElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setReview(await api<Review>(`/review?${new URLSearchParams({ until: endOfToday(), limit: String(SESSION) })}`));
      setError("");
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const finished = !!session?.length && index >= session.length;
  useEffect(() => { if (finished && stepped.current) scoreLine.current?.focus(); }, [finished]);
  // The session over: the counts and what is still due, as they are now.
  useEffect(() => { if (finished) void load(); }, [finished, load]);

  function start() {
    if (!review?.questions.length) return;
    stepped.current = true;
    right.current.clear();
    setSession(review.questions); setIndex(0); setScore(0); setNext(null); setMessage(""); setError("");
  }

  async function answered(question: ReviewQuestion, correct: boolean, answer: { choice?: string; known?: boolean }) {
    if (correct) { right.current.add(question.id); setScore(value => value + 1); }
    try {
      const result = await sendAnswer(question.video_id, question, answer);
      setNext(result.counted && result.due_at ? `Prochaine révision : ${nextReview(result.due_at)}.` : null);
    } catch { setError("La réponse n'a pas pu être enregistrée pour la révision."); }
  }

  async function report(question: ReviewQuestion) {
    setError("");
    try {
      await api(`/videos/${question.video_id}/quiz/${question.id}/report`, { method: "POST" });
      setMessage("Question signalée : elle ne sera plus posée.");
      if (right.current.delete(question.id)) setScore(value => value - 1);
      // The only question of the session reported: no session left, and no score on nothing.
      setSession(current => current && current.length > 1 ? current.filter(item => item.id !== question.id) : null);
      if (session?.length === 1) void load();
      setNext(null);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }

  const question = session && !finished ? session[index] : undefined;
  const left = review ? review.due : 0;

  return <div className="page wide">
    <header className="page-header"><h1>Réviser</h1><p>Les questions de vos quiz reviennent au bon moment : chaque bonne réponse les espace davantage, jusqu&apos;à trois mois ; une erreur les ramène le lendemain. Chacune renvoie au passage de la vidéo qui contient sa réponse.</p></header>
    {message && <p className="success-note" role="status">{message}</p>}
    {error && <div className="error" role="alert">{error}</div>}

    {review !== null && !review.total && <div className="empty-state">Aucune question à réviser pour le moment. Créez un quiz depuis l&apos;onglet « Quiz » d&apos;une vidéo : ses questions arrivent ici.</div>}

    {review !== null && !!review.total && <section className="card review-summary">
      <div className="spread">
        <div>
          <h2>Aujourd&apos;hui</h2>
          <p className="field-hint">{left ? `${left} question${left > 1 ? "s" : ""} à réviser` : "Rien à réviser"}
            {review.week ? ` · ${review.week} ${left ? "de plus " : ""}dans les 7 prochains jours` : ""}
            {!left && review.next_due_at ? ` · prochaine révision : ${nextReview(review.next_due_at)}` : ""}</p>
          <p className="field-hint">{stages.map(stage => `${review.stages[stage.value]} ${review.stages[stage.value] > 1 ? stage.many : stage.one}`).join(" · ")}</p>
        </div>
        <div className="row">
          {!!left && (session === null || finished) && <button type="button" className="btn primary" onClick={start} disabled={loading}>
            {session === null ? `Commencer (${Math.min(left, SESSION)} question${Math.min(left, SESSION) > 1 ? "s" : ""})` : `Continuer (${Math.min(left, SESSION)} de plus)`}</button>}
          <a className="btn" href={`${API}/quiz/anki.txt`} title={ANKI_HINT}><Icon name="download" size={14} />Anki .txt</a>
        </div>
      </div>
    </section>}

    {session !== null && <section className="card quiz-panel">
      <h2>Session de révision</h2>
      {finished && <div className="quiz-end">
        <p className="quiz-score" role="status" ref={scoreLine} tabIndex={-1}>{score} bonne{score > 1 ? "s" : ""} réponse{score > 1 ? "s" : ""} sur {session.length}</p>
        {!left && !loading && <p className="field-hint">Tout est révisé pour aujourd&apos;hui.</p>}
      </div>}
      {question && <QuizCard key={question.id} question={question} hint={`Question ${index + 1} sur ${session.length} · ${question.video_title}`}
        takeFocus={stepped.current}
        source={<Link className="mono entity-time" href={`/videos/${question.video_id}?t=${Math.floor(question.start_seconds)}`} title="Ouvrir la vidéo à ce moment">{formatDuration(question.start_seconds)}</Link>}
        onAnswered={(correct, answer) => void answered(question, correct, answer)}
        onReport={() => void report(question)}
        after={next && <p className="field-hint">{next}</p>}
        nextLabel={index + 1 < session.length ? "Question suivante" : "Voir le score"}
        onNext={() => { setNext(null); setIndex(value => value + 1); }} />}
    </section>}
  </div>;
}
