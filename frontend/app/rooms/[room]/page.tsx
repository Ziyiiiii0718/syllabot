"use client";

// One room: its sub-rooms (drop in slides and practice problems, then generate a quest from
// them) and the room's quest board, with progress and chests tracked for the whole room.
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import QuestBoard from "../../quest/QuestBoard";
import "../../quest/quest.css";

// Goes through the site's own proxy (app/api/b), which adds the API token on the server.
const API = "/api/b";

type SubSummary = { id: string; name: string; materials: string[]; levels: number; questions: number };
type RoomSummary = { id: string; name: string; subrooms: SubSummary[] };
type GenReport = {
  writer: string; check: string; files: number; pages: number; pages_needing_ocr: number;
  levels: number; questions: number; dropped: number; skipped_docs: string[];
  rejected: { prompt: string; reason: string }[];
};

async function send<T>(path: string, init: RequestInit): Promise<T> {
  const res = await fetch(`${API}${path}`, init);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail ?? `${res.status}`);
  return data as T;
}
const json = (body: unknown): RequestInit => ({
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

export default function RoomPage() {
  const roomId = String(useParams().room ?? "");
  const [room, setRoom] = useState<RoomSummary | null>(null);
  const [subName, setSubName] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState("");
  const [boardKey, setBoardKey] = useState(0);   // remount the board after a new quest is generated
  const [reports, setReports] = useState<Record<string, GenReport>>({});

  const load = useCallback(() => {
    send<RoomSummary>(`/rooms/${roomId}`, {}).then(setRoom).catch((e) => setStatus(String(e)));
  }, [roomId]);
  useEffect(load, [load]);

  const addSub = (e: React.FormEvent) => {
    e.preventDefault();
    if (!subName.trim()) return;
    send<RoomSummary>(`/rooms/${roomId}/subrooms`, json({ name: subName }))
      .then((r) => { setRoom(r); setSubName(""); })
      .catch((err) => setStatus(String(err)));
  };

  const upload = async (sub: string, files: FileList | null) => {
    if (!files?.length) return;
    setBusy(sub);
    for (const file of Array.from(files)) {
      const body = new FormData();
      body.append("file", file);
      try {
        const r = await send<{ room: RoomSummary }>(`/rooms/${roomId}/subrooms/${sub}/materials`, { method: "POST", body });
        setRoom(r.room);
      } catch (err) {
        setStatus(`${file.name}: ${err}`);
      }
    }
    setBusy("");
  };

  const remove = (sub: string, file: string) =>
    send<RoomSummary>(`/rooms/${roomId}/subrooms/${sub}/materials/${encodeURIComponent(file)}`, { method: "DELETE" })
      .then(setRoom).catch((err) => setStatus(String(err)));

  const generate = (sub: string) => {
    setBusy(sub); setStatus("");
    send<GenReport & { room: RoomSummary }>(`/rooms/${roomId}/subrooms/${sub}/generate`, json({ per_level: 8 }))
      .then((r) => { setRoom(r.room); setReports((x) => ({ ...x, [sub]: r })); setBoardKey((k) => k + 1); })
      .catch((err) => setStatus(String(err)))
      .finally(() => setBusy(""));
  };

  if (!room) return <main className="quest"><p className="panel">{status || "Loading…"}</p></main>;
  const names = Object.fromEntries(room.subrooms.map((s) => [s.id, s.name]));

  return (
    <main className="quest">
      <nav className="crumbs"><Link href="/rooms">All rooms</Link> / <b>{room.name}</b></nav>

      <section className="subrooms" aria-label="Sub-rooms">
        {room.subrooms.map((s) => {
          const rep = reports[s.id];
          return (
            <div key={s.id} className="panel subroom">
              <h2><span className="pipe" aria-hidden="true" />{s.name}</h2>
              <p className="muted">{s.materials.length} files · {s.questions ? `${s.levels} levels, ${s.questions} questions` : "no quest yet"}</p>
              <ul className="files">
                {s.materials.map((f) => (
                  <li key={f}><span>{f}</span><button type="button" className="x" onClick={() => remove(s.id, f)}>Remove</button></li>
                ))}
              </ul>
              <label className="drop">
                Drop slides or practice problems here (PDF, .txt, .md)
                <input type="file" multiple accept=".pdf,.txt,.md" onChange={(e) => { upload(s.id, e.target.files); e.target.value = ""; }} />
              </label>
              <button className="btn pink" type="button" disabled={!s.materials.length || busy === s.id} onClick={() => generate(s.id)}>
                {busy === s.id ? "Working…" : s.questions ? "Regenerate quest" : "Generate quest"}
              </button>
              {rep && (
                <p className="muted">
                  {rep.questions} questions in {rep.levels} levels from {rep.files} files ({rep.writer} writer, {rep.check} check).
                  {rep.rejected.length > 0 && ` The self-check dropped ${rep.rejected.length} it couldn't tie to the slides.`}
                  {rep.pages_needing_ocr > 0 && ` ${rep.pages_needing_ocr} handwritten pages were skipped.`}
                </p>
              )}
            </div>
          );
        })}
        <form className="panel subroom add" onSubmit={addSub}>
          <h2>New sub-room</h2>
          <input type="text" value={subName} maxLength={60} placeholder="e.g. Unit 4" onChange={(e) => setSubName(e.target.value)} aria-label="Sub-room name" />
          <button className="btn" type="submit">Add</button>
        </form>
      </section>
      {status && <p className="panel">{status}</p>}

      <QuestBoard key={boardKey} base={`/rooms/${roomId}/quest`} groupNames={names}
        emptyHint="Add a sub-room, drop in your slides and generate a quest." />
    </main>
  );
}
