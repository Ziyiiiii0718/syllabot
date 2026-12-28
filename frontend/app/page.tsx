"use client";

import { useState } from "react";

// Calls go to this site's own /api routes, which forward them to the backend with the
// API token added on the server (see lib/backend.ts). The browser never sees the token.

type Citation = { doc_id: string; page: number };
type Source = { doc_id: string; page: number; score: number; text: string };
type AskResponse = { answer: string; abstained: boolean; citations: Citation[]; sources: Source[] };

export default function Home() {
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<AskResponse | null>(null);
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(false);

  async function ask(e: React.FormEvent) {
    e.preventDefault();
    if (!question.trim()) return;
    setLoading(true);
    setStatus("");
    try {
      const res = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail ?? `${res.status}`);
      }
      setResult(await res.json());
    } catch (err) {
      setStatus(`Request failed: ${err}`);
    } finally {
      setLoading(false);
    }
  }

  async function upload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const body = new FormData();
    body.append("file", file);
    setStatus(`Uploading ${file.name}...`);
    try {
      const res = await fetch("/api/upload", { method: "POST", body });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail ?? res.status);
      const ocr = data.pages_needing_ocr ? `, ${data.pages_needing_ocr} handwritten pages skipped (OCR not done yet)` : "";
      setStatus(`Indexed ${data.file}: ${data.pages} pages, ${data.chunks} chunks${ocr}.`);
    } catch (err) {
      setStatus(`Upload failed: ${err}`);
    }
  }

  return (
    <main>
      <h1>Syllabot</h1>
      <p className="muted">Answers only from your uploaded course materials, with page citations. Practice with <a href="/rooms">exam rooms</a> or <a href="/quest">quest mode</a>.</p>

      <label className="muted">
        Upload a PDF or text file: <input type="file" accept=".pdf,.txt,.md" onChange={upload} />
      </label>

      <form onSubmit={ask}>
        <input
          type="text"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="e.g. How do I test whether the slope is zero?"
        />
        <button type="submit" disabled={loading}>{loading ? "Thinking..." : "Ask"}</button>
      </form>

      {status && <p className="muted">{status}</p>}

      {result && (
        <>
          <div className="card">{result.answer}</div>
          {/* TODO (stage 1): make each citation open the PDF at that page. */}
          <h3>Retrieved sources</h3>
          {result.sources.map((s, i) => (
            <details key={i} className="source">
              <summary>
                {s.doc_id}, p.{s.page} (score {s.score.toFixed(3)})
              </summary>
              <div className="card">{s.text}</div>
            </details>
          ))}
        </>
      )}
    </main>
  );
}
