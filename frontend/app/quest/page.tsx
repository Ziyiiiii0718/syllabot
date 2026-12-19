"use client";

// Quest mode: a level map built from the question bank (GET /quest/state). Answers are checked
// by the backend; hearts are tracked here for the current run. See backend/syllabot/quest/.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import "./quest.css";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

type PublicQuestion = { id: string; type: "mc" | "num"; prompt: string; choices?: string[] };
type LevelInfo = {
  id: string; title: string; kind: "level" | "boss";
  unlocked: boolean; cleared: boolean; stars: number; questions: PublicQuestion[];
};
type Goal = {
  id: string; kind: "correct" | "minutes"; target: number; reward: string;
  value: number; ready: boolean; claimed: boolean; claimed_on: string;
};
type Summary = {
  coins: number; streak: number; total_correct: number; total_answered: number;
  study_minutes: number; wrong_book: string[]; unlock_all: boolean; goals: Goal[];
};
type State = { course: string; example_bank: boolean; levels: LevelInfo[]; progress: Summary };
type Feedback = {
  correct: boolean; answer: number; choices: string[]; explanation: string;
  sources: { doc_id: string; page: number }[]; coins_gained: number; streak_bonus: number; progress: Summary;
};
type Run = {
  title: string; levelId: string | null; review: boolean;
  items: PublicQuestion[]; i: number; hearts: number; results: boolean[];
};

const MAX_HEARTS = 3;
const shuffle = <T,>(a: T[]) => {
  const b = a.slice();
  for (let i = b.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [b[i], b[j]] = [b[j], b[i]]; }
  return b;
};

async function call<T>(path: string, body?: unknown, method = body === undefined ? "GET" : "POST"): Promise<T> {
  const res = await fetch(`${API}${path}`, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail ?? `${res.status}`);
  return data as T;
}

function Hearts({ n }: { n: number }) {
  return (
    <span className="hearts" aria-label={`${n} hearts`}>
      {Array.from({ length: MAX_HEARTS }, (_, k) => <span key={k} className={k < n ? "heart on" : "heart"} />)}
    </span>
  );
}

function Stars({ n }: { n: number }) {
  return <span className="stars">{[1, 2, 3].map((k) => <span key={k} className={k <= n ? "star on" : "star"} />)}</span>;
}

export default function QuestPage() {
  const [state, setState] = useState<State | null>(null);
  const [error, setError] = useState("");
  const [run, setRun] = useState<Run | null>(null);
  const [toast, setToast] = useState("");
  const [chest, setChest] = useState<string | null>(null);

  const load = useCallback(() => {
    call<State>("/quest/state").then(setState).catch((e) => setError(`${e}. Is the backend running on ${API}?`));
  }, []);
  useEffect(load, [load]);

  const say = (t: string) => { setToast(t); setTimeout(() => setToast(""), 2600); };
  const setProgress = (p: Summary) => setState((s) => (s ? { ...s, progress: p } : s));

  // Study timer: counts while a run is open and the tab is visible; sent in 30 s batches.
  const pending = useRef(0);
  useEffect(() => {
    const tick = setInterval(() => { if (run && document.visibilityState === "visible") pending.current++; }, 1000);
    const flush = setInterval(() => {
      const s = pending.current; if (!s) return; pending.current = 0;
      call<{ progress: Summary }>("/quest/study", { seconds: s }).then((r) => setProgress(r.progress)).catch(() => {});
    }, 30000);
    return () => { clearInterval(tick); clearInterval(flush); };
  }, [run]);

  const questionById = useMemo(() => {
    const m = new Map<string, PublicQuestion>();
    state?.levels.forEach((lv) => lv.questions.forEach((q) => m.set(q.id, q)));
    return m;
  }, [state]);

  if (error) return <main className="quest"><p className="panel">{error}</p></main>;
  if (!state) return <main className="quest"><p className="panel">Loading…</p></main>;
  const p = state.progress;

  const startLevel = (lv: LevelInfo) => {
    if (!lv.unlocked) { say("Clear the level before this one first."); return; }
    setRun({ title: lv.title, levelId: lv.id, review: false, items: shuffle(lv.questions), i: 0, hearts: MAX_HEARTS, results: [] });
  };
  const startReview = () => {
    const items = shuffle(p.wrong_book.map((id) => questionById.get(id)).filter((q): q is PublicQuestion => !!q)).slice(0, 15);
    if (items.length) setRun({ title: "Wrong-answer review", levelId: null, review: true, items, i: 0, hearts: Infinity, results: [] });
  };
  const closeRun = () => { setRun(null); load(); };

  return (
    <main className="quest">
      <header className="qtop">
        <h1>Syllabot Quest <small>{state.course}{state.example_bank ? " · example bank" : ""}</small></h1>
        <span className="pill coin">{p.coins}</span>
        <span className="pill fire">{p.streak} day streak</span>
        <span className="pill clock">{p.study_minutes} min</span>
      </header>

      <div className="qgrid">
        <section className="world" aria-label="Level map">
          {state.levels.map((lv, i) => (
            <button key={lv.id} type="button"
              className={`node ${lv.kind} ${lv.cleared ? "done" : ""} ${lv.unlocked ? "" : "locked"}`}
              style={{ marginInlineStart: `${[8, 38, 64, 44, 18][i % 5]}%` }}
              onClick={() => startLevel(lv)} aria-disabled={!lv.unlocked}>
              {lv.cleared && <Stars n={lv.stars} />}
              <span className="blk">{lv.unlocked ? (lv.kind === "boss" ? "B" : i + 1) : "?"}</span>
              <span className="lbl">{lv.title}</span>
            </button>
          ))}
        </section>

        <aside className="side">
          <Goals goals={p.goals} onChange={setProgress} onOpen={setChest} say={say} />
          <section className="panel">
            <h2>Wrong-answer book</h2>
            <p><b className="big">{p.wrong_book.length}</b> questions to retry</p>
            <button className="btn cyan" type="button" disabled={!p.wrong_book.length} onClick={startReview}>Review</button>
          </section>
          <section className="panel">
            <h2>Progress</h2>
            <p>{p.total_correct} correct · {p.total_answered ? Math.round((100 * p.total_correct) / p.total_answered) : 0}% accuracy</p>
            <label className="toggle">
              <input type="checkbox" checked={p.unlock_all}
                onChange={(e) => call<{ progress: Summary }>("/quest/settings", { unlock_all: e.target.checked }).then(load)} />
              Unlock every level (exam cram)
            </label>
          </section>
        </aside>
      </div>

      {run && <Play run={run} setRun={setRun} onProgress={setProgress} onClose={closeRun} say={say} coins={p.coins} />}
      {chest !== null && (
        <div className="modal" role="dialog" aria-modal="true">
          <div className="box">
            <div className="chest open" />
            <h2>Chest opened!</h2>
            <p className="reward">{chest}</p>
            <p className="muted">+50 coins</p>
            <button className="btn pink" type="button" onClick={() => setChest(null)}>Collect</button>
          </div>
        </div>
      )}
      {toast && <div className="toast" role="status">{toast}</div>}
    </main>
  );
}

function Goals({ goals, onChange, onOpen, say }: {
  goals: Goal[]; onChange: (p: Summary) => void; onOpen: (reward: string) => void; say: (t: string) => void;
}) {
  const [kind, setKind] = useState<"correct" | "minutes">("correct");
  const [target, setTarget] = useState(100);
  const [reward, setReward] = useState("");
  const open = goals.filter((g) => !g.claimed);
  const unit = (g: Goal) => (g.kind === "minutes" ? "min" : "correct");

  const add = (e: React.FormEvent) => {
    e.preventDefault();
    if (!reward.trim()) { say("Write a reward for yourself."); return; }
    call<{ progress: Summary }>("/quest/goals", { kind, target, reward: reward.trim() })
      .then((r) => { onChange(r.progress); setReward(""); })
      .catch((err) => say(String(err)));
  };
  const openChest = (g: Goal) => {
    if (!g.ready) { say(`${g.target - g.value} ${unit(g)} to go`); return; }
    call<{ reward: string; progress: Summary }>(`/quest/goals/${g.id}/open`, {})
      .then((r) => { onChange(r.progress); onOpen(r.reward); })
      .catch((err) => say(String(err)));
  };

  return (
    <section className="panel">
      <h2>Reward chests</h2>
      {open.map((g) => (
        <div key={g.id} className={`goal ${g.ready ? "ready" : ""}`}>
          <button type="button" className="chest" aria-label={g.ready ? "Open chest" : "Chest locked"} onClick={() => openChest(g)} />
          <div>
            <b>{g.target} {unit(g)} → {g.reward}</b>
            <div className="bar"><i style={{ width: `${Math.min(100, (100 * g.value) / g.target)}%` }} /></div>
            <button type="button" className="x"
              onClick={() => call<{ progress: Summary }>(`/quest/goals/${g.id}`, undefined, "DELETE").then((r) => onChange(r.progress))}>
              Remove
            </button>
          </div>
        </div>
      ))}
      <form className="add" onSubmit={add}>
        <select value={kind} onChange={(e) => setKind(e.target.value as "correct" | "minutes")}>
          <option value="correct">Correct answers</option>
          <option value="minutes">Study minutes</option>
        </select>
        <input type="number" min={1} value={target} onChange={(e) => setTarget(Math.max(1, Number(e.target.value) || 1))} />
        <input type="text" maxLength={60} value={reward} placeholder="Reward, e.g. bubble tea" onChange={(e) => setReward(e.target.value)} />
        <button className="btn pink" type="submit">Put it in a chest</button>
      </form>
    </section>
  );
}

function Play({ run, setRun, onProgress, onClose, say, coins }: {
  run: Run; setRun: (r: Run | null) => void; onProgress: (p: Summary) => void;
  onClose: () => void; say: (t: string) => void; coins: number;
}) {
  const [fb, setFb] = useState<Feedback | null>(null);
  const [num, setNum] = useState("");
  const [picked, setPicked] = useState<number | null>(null);
  const [finished, setFinished] = useState<{ cleared: boolean; stars: number } | null>(null);
  const q = run.items[run.i];
  const order = useMemo(() => shuffle((q?.choices ?? []).map((_, k) => k)), [q]);
  const over = run.hearts <= 0 || run.i >= run.items.length - 1;

  const submit = (response: number | string) => {
    if (fb) return;
    call<Feedback>("/quest/answer", { question_id: q.id, response, review: run.review })
      .then((r) => {
        setFb(r); onProgress(r.progress);
        if (r.streak_bonus) say(`Streak bonus +${r.streak_bonus} coins`);
        setRun({ ...run, hearts: r.correct || run.review ? run.hearts : run.hearts - 1, results: [...run.results, r.correct] });
      })
      .catch((e) => say(String(e)));
  };
  const finish = (hearts: number) => {
    if (run.review || !run.levelId) { setFinished({ cleared: true, stars: 0 }); return; }
    call<{ cleared: boolean; best_stars: number; progress: Summary }>("/quest/finish", { level_id: run.levelId, hearts_left: hearts })
      .then((r) => { onProgress(r.progress); setFinished({ cleared: r.cleared, stars: r.cleared ? hearts : 0 }); });
  };
  const next = () => {
    if (over) return finish(run.hearts);
    setFb(null); setNum(""); setPicked(null); setRun({ ...run, i: run.i + 1 });
  };
  const revive = () => call<{ progress: Summary }>("/quest/revive", {}).then((r) => {
    onProgress(r.progress); setFinished(null); setFb(null); setNum(""); setPicked(null);
    if (run.i + 1 < run.items.length) setRun({ ...run, hearts: 1, i: run.i + 1 }); else finish(1);
  });

  return (
    <div className="play" role="dialog" aria-modal="true" aria-label={run.title}>
      <div className="ptop">
        <h2>{run.title}</h2>
        {run.review ? <span>Review: no hearts lost</span> : <Hearts n={run.hearts} />}
        <button className="btn ghost" type="button" onClick={onClose}>Back to map</button>
      </div>
      <div className="prog">
        {run.items.map((_, k) => <i key={k} className={k < run.results.length ? (run.results[k] ? "ok" : "no") : k === run.i ? "now" : ""} />)}
      </div>
      <div className="stage">
        {finished ? (
          <div className="qcard end">
            <h2>{run.review ? "Review done" : finished.cleared ? "Level cleared!" : "Out of hearts"}</h2>
            {!run.review && <Stars n={finished.stars} />}
            <p>{run.results.filter(Boolean).length} / {run.results.length} correct</p>
            {!finished.cleared && coins >= 30 && run.i + 1 < run.items.length && (
              <button className="btn cyan" type="button" onClick={revive}>Revive for 30 coins</button>
            )}
            <button className="btn pink" type="button" onClick={onClose}>Back to map</button>
          </div>
        ) : (
          <div className="qcard">
            <p className="muted">Question {run.i + 1} / {run.items.length}</p>
            <p className="q">{q.prompt}</p>
            {q.type === "mc" ? (
              <div className="opts">
                {order.map((k, n) => {
                  const cls = fb ? (k === fb.answer ? "right" : k === picked ? "wrong" : "") : "";
                  return (
                    <button key={k} type="button" className={`opt ${cls}`} disabled={!!fb}
                      onClick={() => { setPicked(k); submit(k); }}>
                      <span className="k">{"ABCDEF"[n]}</span><span>{q.choices![k]}</span>
                    </button>
                  );
                })}
              </div>
            ) : (
              <form className="numrow" onSubmit={(e) => { e.preventDefault(); if (num.trim()) submit(num); }}>
                <input type="text" inputMode="decimal" value={num} disabled={!!fb} placeholder="e.g. 0.25 or 1/4"
                  onChange={(e) => setNum(e.target.value)} aria-label="Your answer" />
                <button className="btn pink" type="submit" disabled={!!fb}>Submit</button>
              </form>
            )}
            {fb && (
              <div className={`fb ${fb.correct ? "ok" : "no"}`}>
                <b>{fb.correct ? `Correct! +${fb.coins_gained} coins` : run.review ? "Not yet" : "Wrong: you lose a heart"}</b>
                {!fb.correct && <p>Answer: {q.type === "mc" ? fb.choices[fb.answer] : fb.answer}</p>}
                <p>{fb.explanation}</p>
                {fb.sources.length > 0 && <p className="muted">Source: {fb.sources.map((s) => `${s.doc_id} p.${s.page}`).join(", ")}</p>}
                <button className="btn pink" type="button" onClick={next}>{over ? "See results" : "Next"}</button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
