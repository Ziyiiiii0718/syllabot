"use client";

// Rooms: one per exam ("3A03 Final"). Each room holds sub-rooms per unit; see /rooms/<id>.
import Link from "next/link";
import { useEffect, useState } from "react";
import "../quest/quest.css";

// Goes through the site's own proxy (app/api/b), which adds the API token on the server.
const API = "/api/b";

type SubSummary = { id: string; name: string; materials: string[]; levels: number; questions: number };
type RoomSummary = { id: string; name: string; created: string; subrooms: SubSummary[] };

export default function RoomsPage() {
  const [rooms, setRooms] = useState<RoomSummary[] | null>(null);
  const [name, setName] = useState("");
  const [status, setStatus] = useState("");

  const load = () =>
    fetch(`${API}/rooms`).then((r) => r.json()).then(setRooms)
      .catch(() => setStatus("Couldn't reach the backend. If it was asleep, try again in a minute."));
  useEffect(() => { load(); }, []);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    const res = await fetch(`${API}/rooms`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }),
    });
    const data = await res.json();
    if (!res.ok) { setStatus(data.detail ?? "Couldn't create the room."); return; }
    setName(""); setStatus(""); load();
  };

  return (
    <main className="quest">
      <header className="qtop">
        <h1>Exam rooms <small>One room per exam, a sub-room per unit</small></h1>
        <Link className="pill" href="/">Ask Syllabot</Link>
      </header>

      <form className="panel newroom" onSubmit={create}>
        <h2>New room</h2>
        <input type="text" value={name} maxLength={60} placeholder="e.g. 3A03 Final" onChange={(e) => setName(e.target.value)} aria-label="Room name" />
        <button className="btn pink" type="submit">Build it</button>
      </form>
      {status && <p className="panel">{status}</p>}

      <section className="roomgrid" aria-label="Rooms">
        {rooms?.length === 0 && <p className="panel">No rooms yet. Make one for your next exam.</p>}
        {rooms?.map((r) => {
          const q = r.subrooms.reduce((a, s) => a + s.questions, 0);
          return (
            <Link key={r.id} href={`/rooms/${r.id}`} className="roomcard">
              <span className="castle" aria-hidden="true" />
              <b>{r.name}</b>
              <span className="muted">{r.subrooms.length} sub-rooms · {q} questions</span>
            </Link>
          );
        })}
      </section>
    </main>
  );
}
