"use client";

import React, { useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000/api/v1";
const SAMPLE_TOPICS = ["Apollo 11", "CRISPR gene editing", "Byzantine Empire", "Large language model"];

interface RetrievedParent {
  parent_id: string;
  article_title: string;
  url: string;
  heading_path: string[];
  text: string;
  rrf_score: number;
  rerank_score: number;
}

interface RetrievalDiagnostics {
  retrieval_ms: number;
  rerank_ms: number;
  abstained: boolean;
  top_rerank_score: number;
  candidates: RetrievedParent[];
}

interface CitationDetail {
  tag: string;
  parent_id: string;
  article_title: string;
  section: string;
  url: string;
  rerank_score: number;
  verified: boolean;
  support_ratio: number;
}

interface IngestResult {
  topic: string;
  revision_id: number;
  cached: boolean;
  parent_chunks_count: number;
  child_chunks_count: number;
  linked_articles_ingested: string[];
}

export default function WikiLensPage() {
  const [topicInput, setTopicInput] = useState("Apollo 11");
  const [includeLinked, setIncludeLinked] = useState(1);
  const [ingesting, setIngesting] = useState(false);
  const [ingestInfo, setIngestInfo] = useState<IngestResult | null>(null);
  const [ingestError, setIngestError] = useState<string | null>(null);

  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState("");
  const [citations, setCitations] = useState<CitationDetail[]>([]);
  const [diagnostics, setDiagnostics] = useState<RetrievalDiagnostics | null>(null);
  const [totalMs, setTotalMs] = useState<number | null>(null);
  const [highlightedId, setHighlightedId] = useState<string | null>(null);

  async function handleIngest(selectedTopic?: string) {
    const target = (selectedTopic ?? topicInput).trim();
    if (!target) return;
    setTopicInput(target);
    setIngesting(true);
    setIngestError(null);

    try {
      const res = await fetch(`${API_BASE}/ingest`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          topic: target,
          include_linked_articles: includeLinked,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        const msg =
          typeof data.detail === "string"
            ? data.detail
            : data.detail?.message || "Ingest failed";
        throw new Error(msg);
      }
      setIngestInfo(data);
    } catch (err: unknown) {
      setIngestError(err instanceof Error ? err.message : "Failed to ingest topic");
    } finally {
      setIngesting(false);
    }
  }

  async function handleAsk(e: React.FormEvent) {
    e.preventDefault();
    if (!question.trim() || asking) return;

    setAsking(true);
    setAnswer("");
    setCitations([]);
    setDiagnostics(null);
    setTotalMs(null);
    setHighlightedId(null);

    try {
      const res = await fetch(`${API_BASE}/chat/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: question.trim(),
          topic_filter: ingestInfo?.topic || null,
        }),
      });

      if (!res.body) throw new Error("No response stream");
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const lines = buffer.split("\n\n");
        buffer = lines.pop() || "";

        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          const payload = JSON.parse(line.slice(6));
          if (payload.type === "token") {
            setAnswer((prev) => prev + payload.content);
          } else if (payload.type === "metadata") {
            setCitations(payload.citations || []);
            setDiagnostics(payload.diagnostics || null);
            setTotalMs(payload.total_ms ?? null);
          }
        }
      }
    } catch (err: unknown) {
      setAnswer(`Error: ${err instanceof Error ? err.message : "Request failed"}`);
    } finally {
      setAsking(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* Top Header */}
      <header className="border-b border-slate-800 px-6 py-4 flex items-center justify-between bg-slate-900/70">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-white">
            WikiLens{" "}
            <span className="text-xs font-mono bg-indigo-500/20 text-indigo-300 px-2 py-0.5 rounded ml-2">
              Hybrid RRF + Rerank RAG
            </span>
          </h1>
          <p className="text-xs text-slate-400 mt-0.5">
            Parent-Child Wikipedia Knowledge Engine with Deterministic Citation Verification
          </p>
        </div>
        <div className="text-xs font-mono text-slate-400">
          {ingestInfo ? (
            <span className="text-emerald-400">
              Indexed: {ingestInfo.topic} ({ingestInfo.child_chunks_count} chunks
              {ingestInfo.cached ? " · cached" : ""})
            </span>
          ) : (
            <span>No topic indexed yet</span>
          )}
        </div>
      </header>

      {/* Main Split-Screen Workspace */}
      <main className="flex-1 grid grid-cols-1 lg:grid-cols-12">
        {/* Left Pane: Topic Ingestion & Streaming Q&A */}
        <section className="lg:col-span-7 p-6 border-r border-slate-800 flex flex-col gap-6">
          {/* Ingestion Box */}
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
            <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
              1. Index Wikipedia Knowledge Graph
            </label>
            <div className="flex flex-wrap gap-2">
              <input
                type="text"
                value={topicInput}
                onChange={(e) => setTopicInput(e.target.value)}
                placeholder="Enter Wikipedia article title..."
                className="flex-1 min-w-[200px] bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-indigo-500"
              />
              <select
                value={includeLinked}
                onChange={(e) => setIncludeLinked(Number(e.target.value))}
                className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-300"
                title="Linked sub-articles to crawl"
              >
                <option value={0}>Primary only</option>
                <option value={1}>+1 Linked article</option>
                <option value={2}>+2 Linked articles</option>
              </select>
              <button
                onClick={() => handleIngest()}
                disabled={ingesting}
                className="bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-sm font-medium px-4 py-2 rounded-lg transition"
              >
                {ingesting ? "Indexing..." : "Index Topic"}
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-2 mt-3">
              <span className="text-xs text-slate-500">Quick presets:</span>
              {SAMPLE_TOPICS.map((t) => (
                <button
                  key={t}
                  onClick={() => handleIngest(t)}
                  disabled={ingesting}
                  className="text-xs bg-slate-800 hover:bg-slate-700 text-slate-300 px-2.5 py-1 rounded-md transition"
                >
                  {t}
                </button>
              ))}
            </div>

            {ingestError && <p className="text-xs text-rose-400 mt-2">{ingestError}</p>}
            {ingestInfo && (
              <p className="text-xs text-slate-400 mt-2">
                Rev <span className="font-mono">#{ingestInfo.revision_id}</span> ·{" "}
                {ingestInfo.parent_chunks_count} parent sections / {ingestInfo.child_chunks_count}{" "}
                child chunks
                {ingestInfo.linked_articles_ingested.length > 0 &&
                  ` · Linked: ${ingestInfo.linked_articles_ingested.join(", ")}`}
              </p>
            )}
          </div>

          {/* Question Input */}
          <form onSubmit={handleAsk} className="bg-slate-900 border border-slate-800 rounded-xl p-4">
            <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
              2. Ask a Grounded Question
            </label>
            <div className="flex gap-2">
              <input
                type="text"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="e.g., What caused Program Alarm 1202 during descent?"
                className="flex-1 bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-indigo-500"
              />
              <button
                type="submit"
                disabled={asking || !question.trim()}
                className="bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-sm font-medium px-5 py-2 rounded-lg transition"
              >
                {asking ? "Running..." : "Ask"}
              </button>
            </div>
          </form>

          {/* Answer Output + Verified Citations */}
          {(answer || asking) && (
            <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Grounded Response
                </span>
                {diagnostics?.abstained && (
                  <span className="text-xs font-mono bg-amber-500/20 text-amber-300 px-2.5 py-0.5 rounded">
                    ABSTENTION GATE TRIGGERED
                  </span>
                )}
              </div>

              <div className="text-sm leading-relaxed text-slate-200 whitespace-pre-wrap">
                {answer || "Retrieving & reranking candidates..."}
              </div>

              {citations.length > 0 && (
                <div className="pt-3 border-t border-slate-800">
                  <p className="text-xs font-semibold text-slate-400 mb-2">
                    Verified Citations (Click to inspect chunk):
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {citations.map((cit) => (
                      <button
                        key={cit.tag}
                        onClick={() => setHighlightedId(cit.parent_id)}
                        className={`text-xs px-2.5 py-1.5 rounded-lg border text-left transition ${
                          cit.verified
                            ? "bg-emerald-950/40 border-emerald-700/60 text-emerald-200 hover:bg-emerald-900/50"
                            : "bg-rose-950/40 border-rose-700/60 text-rose-200"
                        }`}
                      >
                        <span className="font-mono font-bold">[{cit.tag}]</span> {cit.section} ·{" "}
                        <span className="font-mono">
                          {cit.verified
                            ? `✓ ${(cit.support_ratio * 100).toFixed(0)}%`
                            : "⚠ unverified"}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </section>

        {/* Right Pane: Retrieval Diagnostics Drawer */}
        <aside className="lg:col-span-5 p-6 bg-slate-900/30 flex flex-col gap-4 overflow-y-auto">
          <div className="flex items-center justify-between">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Retrieval & Reranker Diagnostics
            </h2>
            {totalMs !== null && (
              <span className="text-xs font-mono text-indigo-300">Total: {totalMs} ms</span>
            )}
          </div>

          {!diagnostics ? (
            <div className="border border-dashed border-slate-800 rounded-xl p-8 text-center text-xs text-slate-500">
              Ask a question to inspect Hybrid RRF scores, Cohere Rerank 3.5 confidence, abstinence
              gating, and stage latency.
            </div>
          ) : (
            <>
              {/* Latency & Confidence Telemetry Bar */}
              <div className="grid grid-cols-3 gap-2">
                <div className="bg-slate-900 border border-slate-800 rounded-lg p-3">
                  <div className="text-[11px] text-slate-400">Hybrid Retrieval</div>
                  <div className="text-sm font-mono font-semibold text-white mt-0.5">
                    {diagnostics.retrieval_ms} ms
                  </div>
                </div>
                <div className="bg-slate-900 border border-slate-800 rounded-lg p-3">
                  <div className="text-[11px] text-slate-400">Cross-Encoder</div>
                  <div className="text-sm font-mono font-semibold text-white mt-0.5">
                    {diagnostics.rerank_ms} ms
                  </div>
                </div>
                <div className="bg-slate-900 border border-slate-800 rounded-lg p-3">
                  <div className="text-[11px] text-slate-400">Top Rerank Score</div>
                  <div
                    className={`text-sm font-mono font-semibold mt-0.5 ${
                      diagnostics.abstained ? "text-amber-400" : "text-emerald-400"
                    }`}
                  >
                    {diagnostics.top_rerank_score.toFixed(4)}
                  </div>
                </div>
              </div>

              {/* Ranked Candidate Chunks */}
              <div className="space-y-3">
                {diagnostics.candidates.map((cand, idx) => {
                  const isSelected = highlightedId === cand.parent_id;
                  return (
                    <div
                      key={cand.parent_id}
                      className={`bg-slate-900 border rounded-xl p-3.5 transition ${
                        isSelected
                          ? "border-indigo-500 ring-1 ring-indigo-500"
                          : "border-slate-800"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2 mb-1.5">
                        <span className="text-xs font-mono font-bold text-indigo-300">
                          [C{idx + 1}] {cand.article_title} — {cand.heading_path.join(" > ")}
                        </span>
                      </div>
                      <div className="flex gap-3 text-[11px] font-mono text-slate-400 mb-2">
                        <span>
                          Rerank:{" "}
                          <strong className="text-emerald-300">
                            {cand.rerank_score.toFixed(4)}
                          </strong>
                        </span>
                        <span>RRF: {cand.rrf_score.toFixed(4)}</span>
                      </div>
                      <p className="text-xs text-slate-300 leading-relaxed line-clamp-4">
                        {cand.text}
                      </p>
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </aside>
      </main>
    </div>
  );
}