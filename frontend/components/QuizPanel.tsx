"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, formatDuration } from "../lib/api";
import { Icon } from "./Icons";

type Question = {
  id: string; kind: "qcm" | "vrai_faux" | "carte"; question: string; choices: string[]; answer: string;
  excerpt: string; start_seconds: number; end_seconds: number;
};
type Quiz = { questions: Question[]; reported: number; created_at: string | null; job: { id: string; status: string; progress: number | null } | null; error: string | null };
const JOB_POLL_MS = 3000;

/**
 * Feuille de route n° 4, phase 3, lot A: questions on the video, one at a time. After an answer, the
 * passage that holds it, with its time. « Signaler » removes a wrong or ambiguous question.
 */
export default function QuizPanel({ videoId, completed, onSeek }: { videoId: string; completed: boolean; onSeek?: (seconds: number) => void }) {
  const [quiz, setQuiz] = useState<Quiz | null>(null);
  const [index, setIndex] = useState(0);
  // The choice made, or "shown" for a card whose answer is shown, then "known" / "unknown" once assessed.
  const [picked, setPicked] = useState<string | null>(null);
  const [score, setScore] = useState(0);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  // The control that had the focus disappears at each step (choices disabled, « Voir la réponse »,
  // « Question suivante »): the focus moves to what comes next. Not on the first load.
  const nextButton = useRef<HTMLButtonElement>(null);
  const knownButton = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLParagraphElement>(null);
  const stepped = useRef(false);
  useEffect(() => {
    if (!stepped.current) return;
    if (picked === "shown") knownButton.current?.focus();
    else if (picked !== null) nextButton.current?.focus();
    else heading.current?.focus();
  }, [index, picked]);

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
  useEffect(() => { stepped.current = false; setIndex(0); setPicked(null); setScore(0); }, [createdAt]);

  async function create() {
    if (quiz?.questions.length && !window.confirm("Remplacer ce quiz par de nouvelles questions ? Les questions actuelles restent jusqu'à ce que les nouvelles soient prêtes.")) return;
    setAsking(true); setError(""); setMessage("");
    try { setQuiz(await api<Quiz>(`/videos/${videoId}/quiz`, { method: "POST" })); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setAsking(false); }
  }

  async function report(question: Question) {
    setError(""); setMessage("");
    try {
      const next = await api<Quiz>(`/videos/${videoId}/quiz/${question.id}/report`, { method: "POST" });
      setQuiz(next); setPicked(null);
      setMessage("Question signalée : elle ne sera plus posée.");
      // The next question takes its place; the score keeps only the questions still asked.
      if (picked === question.answer || picked === "known") setScore(value => value - 1);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }

  function choose(choice: string, question: Question) {
    if (picked) return;
    stepped.current = true;
    setPicked(choice);
    if (choice === question.answer) setScore(value => value + 1);
  }

  function assess(known: boolean) {
    stepped.current = true;
    setPicked(known ? "known" : "unknown");
    if (known) setScore(value => value + 1);
  }

  function restart() { stepped.current = true; setIndex(0); setPicked(null); setScore(0); }

  if (quiz === null) return error ? <div className="error" role="alert">{error}</div> : null;
  const questions = quiz.questions;
  const question = questions[index] as Question | undefined;
  const finished = !!questions.length && index >= questions.length;
  const answered = picked !== null && picked !== "shown";

  return <section className="card quiz-panel">
    <div className="spread">
      <h2>Quiz</h2>
      {completed && !job && <button type="button" className="btn small" onClick={() => void create()} disabled={asking}
        title={questions.length ? "Remplacer ce quiz par de nouvelles questions" : undefined}>
        {asking ? "Lancement…" : questions.length ? <><Icon name="sparkle" size={12} />Régénérer</> : "Créer un quiz"}</button>}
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
      <p className="quiz-score" role="status" ref={heading} tabIndex={-1}>{score} bonne{score > 1 ? "s" : ""} réponse{score > 1 ? "s" : ""} sur {questions.length}</p>
      <button type="button" className="btn small" onClick={restart}>Recommencer</button>
    </div>}

    {question && <div className="quiz-question">
      <p className="field-hint">Question {index + 1} sur {questions.length}{question.kind === "vrai_faux" ? " · vrai ou faux" : ""}</p>
      <p className="quiz-text" ref={heading} tabIndex={-1}>{question.question}</p>
      {question.kind === "carte"
        ? picked === null && <button type="button" className="btn small" onClick={() => { stepped.current = true; setPicked("shown"); }}>Voir la réponse</button>
        : <div className="quiz-choices">{question.choices.map(choice => {
          const state = picked === null ? "" : choice === question.answer ? " right" : choice === picked ? " wrong" : "";
          return <button type="button" key={choice} className={`btn quiz-choice${state}`} onClick={() => choose(choice, question)}
            disabled={picked !== null}>{choice}</button>;
        })}</div>}
      {picked !== null && <div className="quiz-answer" aria-live="polite">
        {question.kind === "carte"
          ? <p><strong>Réponse :</strong> {question.answer}</p>
          : <p className={picked === question.answer ? "quiz-verdict right" : "quiz-verdict wrong"}>
            {picked === question.answer ? "Bonne réponse." : `La réponse était : ${question.answer}.`}</p>}
        <p className="quiz-source">
          {onSeek && <><button type="button" className="timestamp-link mono" onClick={() => onSeek(question.start_seconds)} title="Aller à ce moment de la vidéo">{formatDuration(question.start_seconds)}</button>{" "}</>}
          « {question.excerpt} »</p>
        {question.kind === "carte" && picked === "shown" && <div className="row">
          <button type="button" ref={knownButton} className="btn small" onClick={() => assess(true)}>Je savais</button>
          <button type="button" className="btn small" onClick={() => assess(false)}>Je ne savais pas</button>
        </div>}
      </div>}
      <div className="spread quiz-actions">
        <button type="button" className="text-link link-button" onClick={() => void report(question)}
          title="Question fausse ou ambiguë : elle ne sera plus posée">Signaler</button>
        {answered && <button type="button" ref={nextButton} className="btn small primary" onClick={() => { stepped.current = true; setIndex(value => value + 1); setPicked(null); }}>
          {index + 1 < questions.length ? "Question suivante" : "Voir le score"}</button>}
      </div>
    </div>}
  </section>;
}
