"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { API, api, formatDuration } from "../lib/api";
import { ANKI_HINT, sendAnswer, type Question } from "../lib/quiz";
import { Icon } from "./Icons";
import QuizCard from "./QuizCard";

type Quiz = { questions: Question[]; reported: number; created_at: string | null; job: { id: string; status: string; progress: number | null } | null; error: string | null };
const JOB_POLL_MS = 3000;

/**
 * Feuille de route n° 4, phase 3, lot A: questions on the video, one at a time. After an answer, the
 * passage that holds it, with its time. « Signaler » removes a wrong or ambiguous question.
 * Lot B: an answer to a question that is due counts for its spaced review (« Réviser »).
 */
export default function QuizPanel({ videoId, completed, onSeek }: { videoId: string; completed: boolean; onSeek?: (seconds: number) => void }) {
  const [quiz, setQuiz] = useState<Quiz | null>(null);
  const [index, setIndex] = useState(0);
  // A new round (« Recommencer ») asks the same questions again, unanswered.
  const [round, setRound] = useState(0);
  const [score, setScore] = useState(0);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  // The questions answered right in this round, so that a reported one leaves the score.
  const right = useRef(new Set<string>());
  // Focus moves with the steps, never on the first load nor when a new quiz arrives on its own.
  const stepped = useRef(false);
  const scoreLine = useRef<HTMLParagraphElement>(null);

  const load = useCallback(async () => {
    try { setQuiz(await api<Quiz>(`/videos/${videoId}/quiz`)); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }, [videoId]);
  useEffect(() => { void load(); }, [load]);

  // A quiz being written: its progress, then the questions, from the first one.
  const job = quiz?.job ?? null;
  useEffect(() => {
    if (!job) return;
    const timer = window.setInterval(() => void load(), JOB_POLL_MS);
    return () => window.clearInterval(timer);
  }, [job, load]);
  const createdAt = quiz?.created_at;
  // A new quiz (a job finished, maybe minutes later): back to its start, without taking the focus.
  // Its first card is drawn before this effect runs: `shown` keeps it from taking the focus meanwhile.
  const shown = useRef(createdAt);
  useEffect(() => { shown.current = createdAt; stepped.current = false; right.current.clear(); setIndex(0); setScore(0); }, [createdAt]);

  const questions = quiz?.questions ?? [];
  const finished = !!questions.length && index >= questions.length;
  useEffect(() => { if (finished && stepped.current) scoreLine.current?.focus(); }, [finished]);

  async function create() {
    if (quiz?.questions.length && !window.confirm("Remplacer ce quiz par de nouvelles questions ? Les questions actuelles restent jusqu'à ce que les nouvelles soient prêtes, puis leur suivi de révision est perdu.")) return;
    setAsking(true); setError(""); setMessage("");
    try { setQuiz(await api<Quiz>(`/videos/${videoId}/quiz`, { method: "POST" })); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setAsking(false); }
  }

  async function report(question: Question) {
    setError(""); setMessage("");
    try {
      const next = await api<Quiz>(`/videos/${videoId}/quiz/${question.id}/report`, { method: "POST" });
      stepped.current = true;
      setQuiz(next);
      setMessage("Question signalée : elle ne sera plus posée.");
      // The next question takes its place; the score keeps only the questions still asked.
      if (right.current.delete(question.id)) setScore(value => value - 1);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }

  function answered(question: Question, correct: boolean, answer: { choice?: string; known?: boolean }) {
    stepped.current = true;
    if (correct) { right.current.add(question.id); setScore(value => value + 1); }
    sendAnswer(videoId, question, answer).catch(() => setError("La réponse n'a pas pu être enregistrée pour la révision."));
  }

  function restart() { stepped.current = true; right.current.clear(); setRound(value => value + 1); setIndex(0); setScore(0); }

  if (quiz === null) return error ? <div className="error" role="alert">{error}</div> : null;
  const question = questions[index] as Question | undefined;

  return <section className="card quiz-panel">
    <div className="spread">
      <h2>Quiz</h2>
      <div className="row">
        {completed && !job && <button type="button" className="btn small" onClick={() => void create()} disabled={asking}
          title={questions.length ? "Remplacer ce quiz par de nouvelles questions" : undefined}>
          {asking ? "Lancement…" : questions.length ? <><Icon name="sparkle" size={12} />Régénérer</> : "Créer un quiz"}</button>}
        {!!questions.length && <a className="btn small" href={`${API}/quiz/anki.txt?video_id=${videoId}`} title={ANKI_HINT}><Icon name="download" size={12} />Anki .txt</a>}
      </div>
    </div>
    {message && <p className="success-note" role="status">{message}</p>}
    {error && <div className="error" role="alert">{error}</div>}
    {quiz.error && !job && <div className="error" role="alert">{quiz.error}</div>}
    {job && <div className="connections-job">
      <p className="field-hint" role="status">Création du quiz en cours. Elle passe après les analyses et ne les ralentit pas.</p>
      <div className="progress-track small" role="progressbar" aria-label="Création du quiz" aria-valuemin={0} aria-valuemax={100} aria-valuenow={job.progress ?? 0}><div style={{ width: `${job.progress ?? 0}%` }} /></div>
      {job.status === "QUEUED" && <span className="field-hint">En attente dans la file…</span>}
    </div>}
    {!questions.length && !job && <p className="muted">{completed
      ? "Des questions tirées de la vidéo, pour vérifier ce que vous en avez retenu. Chacune renvoie au passage qui contient sa réponse."
      : "Le quiz se crée une fois la vidéo analysée."}</p>}

    {finished && <div className="quiz-end">
      <p className="quiz-score" role="status" ref={scoreLine} tabIndex={-1}>{score} bonne{score > 1 ? "s" : ""} réponse{score > 1 ? "s" : ""} sur {questions.length}</p>
      <p className="field-hint">Ces questions reviennent dans <Link className="text-link" href="/review">Réviser</Link> au fil des jours : une bonne réponse les espace, une erreur les ramène le lendemain.</p>
      <button type="button" className="btn small" onClick={restart}>Recommencer</button>
    </div>}

    {question && <QuizCard key={`${question.id}-${round}`} question={question} hint={`Question ${index + 1} sur ${questions.length}`}
      takeFocus={stepped.current && shown.current === quiz.created_at}
      source={onSeek && <button type="button" className="timestamp-link mono" onClick={() => onSeek(question.start_seconds)} title="Aller à ce moment de la vidéo">{formatDuration(question.start_seconds)}</button>}
      onAnswered={(correct, answer) => answered(question, correct, answer)}
      onReport={() => void report(question)}
      nextLabel={index + 1 < questions.length ? "Question suivante" : "Voir le score"}
      onNext={() => setIndex(value => value + 1)} />}
  </section>;
}
