"use client";

import React, { useEffect, useMemo, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000/api/v1";

const SAMPLE_TOPICS = [
  { label: "Apollo 11", hint: "Spaceflight & mission telemetry" },
  { label: "Manchester United", hint: "Club history & stadium grounds" },
  { label: "CRISPR gene editing", hint: "Molecular biology & mechanisms" },
  { label: "Byzantine Empire", hint: "Historical timeline & administration" },
];

const SUGGESTED_QUESTIONS: Record<string, string[]> = {
  "Apollo 11": [
    "What caused Program Alarm 1202 during descent?",
    "What year was it?",
    "Which minerals were discovered in the lunar samples?",
  ],
  "Manchester United F.C.": [
    "Where do they play?",
    "How many top-flight league titles have they won?",
    "What happened in the 1998–99 season?",
  ],
};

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
  const [ingestProgress, setIngestProgress] = useState(0);
  const [ingestStageText, setIngestStageText] = useState("");
  const [ingestInfo, setIngestInfo] = useState<IngestResult | null>(null);
  const [ingestError, setIngestError] = useState<string | null>(null);

  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState("");
  const [citations, setCitations] = useState<CitationDetail[]>([]);
  const [diagnostics, setDiagnostics] = useState<RetrievalDiagnostics | null>(null);
  const [totalMs, setTotalMs] = useState<number | null>(null);
  const [highlightedId, setHighlightedId] = useState<string | null>(null);
  const [expandedChunks, setExpandedChunks] = useState<Record<string, boolean>>({});

  // Pre-warm Render container as soon as the user lands on the page
  useEffect(() => {
    fetch(`${API_BASE}/health`).catch(() => {});
  }, []);

  const activeSuggestions = useMemo(() => {
    if (!ingestInfo) return SUGGESTED_QUESTIONS["Apollo 11"];
    return (
      SUGGESTED_QUESTIONS[ingestInfo.topic] || [
        `Summarise the key background of ${ingestInfo.topic}.`,
        `What are the most notable milestones of ${ingestInfo.topic}?`,
        "When did it happen?",
      ]
    );
  }, [ingestInfo]);

  async function handleIngest(selectedTopic?: string) {
    const target = (selectedTopic ?? topicInput).trim();
    if (!target) return;
    setTopicInput(target);
    setIngesting(true);
    setIngestError(null);
    setIngestProgress(6);
    setIngestStageText("Connecting to ingestion pipeline...");

    // Inform the user if Render's free tier is waking from a cold start
    const coldStartTimer = window.setTimeout(() => {
      setIngestProgress((prev) => (prev < 12 ? 10 : prev));
      setIngestStageText("Waking cloud API container (cold start takes ~15–25s)...");
    }, 3000);

    try {
      const res = await fetch(`${API_BASE}/ingest/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          topic: target,
          include_linked_articles: includeLinked,
        }),
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        const msg =
          typeof errData.detail === "string"
            ? errData.detail
            : errData.detail?.message || "Failed to index Wikipedia article";
        throw new Error(msg);
      }

      if (!res.body) throw new Error("No ingestion stream received from server");

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const events = buffer.split(/\r?\n\r?\n/);
        buffer = events.pop() || "";

        for (const rawEvent of events) {
          const line = rawEvent.trim();
          if (!line.startsWith("data:")) continue;
          const jsonStr = line.replace(/^data:\s*/, "");
          if (!jsonStr) continue;

          const evt = JSON.parse(jsonStr);
          window.clearTimeout(coldStartTimer);

          if (evt.stage === "error") {
            const optionsNote =
              Array.isArray(evt.options) && evt.options.length > 0
                ? ` Try one of: ${evt.options.slice(0, 5).join(", ")}`
                : "";
            throw new Error(`${evt.detail}${optionsNote}`);
          }

          if (typeof evt.progress === "number") {
            setIngestProgress(evt.progress);
          }
          if (typeof evt.detail === "string") {
            setIngestStageText(evt.detail);
          }

          if (evt.stage === "complete" && evt.result) {
            setIngestInfo(evt.result);
            setAnswer("");
            setCitations([]);
            setDiagnostics(null);
            setTotalMs(null);
            setHighlightedId(null);
          }
        }
      }
    } catch (err: unknown) {
      setIngestError(err instanceof Error ? err.message : "Failed to ingest topic");
    } finally {
      window.clearTimeout(coldStartTimer);
      setIngesting(false);
    }
  }

  async function runQuestion(rawQuestion: string) {
    const trimmed = rawQuestion.trim();
    if (!trimmed || asking) return;

    setQuestion(trimmed);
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
          question: trimmed,
          topic_filter: ingestInfo?.topic || null,
        }),
      });

      if (!res.body) throw new Error("No response stream received from server");
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const lines = buffer.split(/\r?\n\r?\n/);
        buffer = lines.pop() || "";

        for (const rawLine of lines) {
          const line = rawLine.trim();
          if (!line.startsWith("data:")) continue;
          const jsonStr = line.replace(/^data:\s*/, "");
          if (!jsonStr) continue;

          const payload = JSON.parse(jsonStr);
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

  function handleAsk(e: React.FormEvent) {
    e.preventDefault();
    void runQuestion(question);
  }

  function toggleChunkExpand(parentId: string) {
    setExpandedChunks((prev) => ({ ...prev, [parentId]: !prev[parentId] }));
  }

  function renderAnswerWithBadges(text: string) {
    const parts = text.split(/(\[C\d+\])/g);
    return parts.map((part, idx) => {
      const match = part.match(/^\[(C\d+)\]$/);
      if (!match) return <React.Fragment key={idx}>{part}</React.Fragment>;
      const tag = match[1];
      const cit = citations.find((c) => c.tag === tag);
      return (
        <button
          key={idx}
          type="button"
          onClick={() => cit && setHighlightedId(cit.parent_id)}
          title={cit ? `${cit.section} (${(cit.support_ratio * 100).toFixed(0)}% verified)` : tag}
          className="inline-flex items-center mx-0.5 px-1.5 py-0.5 rounded text-xs font-mono font-semibold bg-indigo-500/20 text-indigo-300 border border-indigo-400/40 hover:bg-indigo-500/30 transition cursor-pointer align-baseline"
        >
          {part}
        </button>
      );
    });
  }

  return (
    <div className="min-h-screen bg-[#070B14] text-slate-100 flex flex-col selection:bg-indigo-500/30">
      {/* Ambient Top Gradient Bar */}
      <div className="h-1 w-full bg-gradient-to-r from-indigo-500 via-sky-400 to-emerald-400" />

      {/* Header */}
      <header className="border-b border-slate-800/80 bg-slate-950/80 backdrop-blur-md sticky top-0 z-20">
        <div className="max-w-7xl mx-auto px-6 py-4 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-indigo-500 to-sky-500 flex items-center justify-center font-mono font-bold text-white shadow-lg shadow-indigo-500/20">
              W
            </div>
            <div>
              <div className="flex items-center gap-2.5">
                <h1 className="text-lg font-bold tracking-tight text-white">WikiLens</h1>
                <span className="text-[11px] font-mono bg-indigo-500/15 text-indigo-300 border border-indigo-500/30 px-2 py-0.5 rounded-full">
                  Hybrid RRF + Rerank 3.5
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Parent-Child Wikipedia RAG with Deterministic Citation Verification
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            {ingestInfo ? (
              <div className="flex items-center gap-2 bg-emerald-950/50 border border-emerald-700/50 px-3 py-1.5 rounded-full text-xs">
                <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
                <span className="font-medium text-emerald-200">{ingestInfo.topic}</span>
                <span className="font-mono text-emerald-400/80">
                  · {ingestInfo.child_chunks_count} chunks
                  {ingestInfo.cached ? " (cached)" : ""}
                </span>
              </div>
            ) : (
              <div className="flex items-center gap-2 bg-slate-900 border border-slate-800 px-3 py-1.5 rounded-full text-xs text-slate-400">
                <span className="h-2 w-2 rounded-full bg-slate-600" />
                <span>Awaiting topic index</span>
              </div>
            )}
          </div>
        </div>
      </header>

      {/* Workspace */}
      <main className="flex-1 max-w-7xl w-full mx-auto px-6 py-6 grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left Column: Ingestion & Grounded Q&A */}
        <section className="lg:col-span-7 flex flex-col gap-6">
          {/* Step 1: Index Wikipedia Knowledge Graph */}
          <div className="bg-slate-900/70 border border-slate-800/90 rounded-2xl p-5 shadow-xl shadow-black/20">
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2">
                <span className="h-5 w-5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-500/40 text-xs font-mono flex items-center justify-center">
                  1
                </span>
                <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Index Wikipedia Knowledge Graph
                </h2>
              </div>
              <span className="text-[11px] text-slate-500">Typo-tolerant OpenSearch enabled</span>
            </div>

            <div className="flex flex-wrap sm:flex-nowrap gap-2.5">
              <input
                type="text"
                value={topicInput}
                onChange={(e) => setTopicInput(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && handleIngest()}
                placeholder="Enter any Wikipedia topic (e.g., Apollo 11)..."
                className="flex-1 min-w-[200px] bg-slate-950/90 border border-slate-700/80 rounded-xl px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 transition"
              />
              <select
                value={includeLinked}
                onChange={(e) => setIncludeLinked(Number(e.target.value))}
                className="bg-slate-950/90 border border-slate-700/80 rounded-xl px-3 py-2.5 text-sm text-slate-300 focus:outline-none focus:border-indigo-500"
                title="Number of linked lead articles to crawl"
              >
                <option value={0}>Primary only</option>
                <option value={1}>+1 Linked article</option>
                <option value={2}>+2 Linked articles</option>
              </select>
              <button
                type="button"
                onClick={() => handleIngest()}
                disabled={ingesting || !topicInput.trim()}
                className="bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-sm font-semibold px-5 py-2.5 rounded-xl shadow-lg shadow-indigo-600/20 transition cursor-pointer"
              >
                {ingesting ? "Indexing..." : "Index Topic"}
              </button>
            </div>

            {/* Live Ingestion Progress Bar */}
            {ingesting && (
              <div className="mt-3.5 bg-slate-950/70 border border-slate-800/90 rounded-xl px-3.5 py-2.5 space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-indigo-200 font-medium truncate pr-3">
                    {ingestStageText}
                  </span>
                  <span className="font-mono text-indigo-300 shrink-0">{ingestProgress}%</span>
                </div>
                <div className="h-2 w-full bg-slate-800 rounded-full overflow-hidden">
                  <div
                    className="h-full bg-gradient-to-r from-indigo-500 via-sky-400 to-emerald-400 rounded-full transition-all duration-300 ease-out"
                    style={{ width: `${ingestProgress}%` }}
                  />
                </div>
              </div>
            )}

            {/* Quick Presets */}
            <div className="mt-3.5 pt-3.5 border-t border-slate-800/70">
              <span className="block text-[11px] font-medium text-slate-500 mb-2">
                Quick presets (one-click ingest):
              </span>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                {SAMPLE_TOPICS.map((item) => {
                  const isActive =
                    ingestInfo?.topic.toLowerCase().includes(item.label.toLowerCase());
                  return (
                    <button
                      key={item.label}
                      type="button"
                      onClick={() => handleIngest(item.label)}
                      disabled={ingesting}
                      className={`text-left p-2.5 rounded-xl border transition cursor-pointer ${
                        isActive
                          ? "bg-indigo-950/40 border-indigo-500/60 text-indigo-200"
                          : "bg-slate-950/60 border-slate-800 hover:border-slate-700 text-slate-300"
                      }`}
                    >
                      <div className="text-xs font-semibold truncate">{item.label}</div>
                      <div className="text-[10px] text-slate-500 truncate mt-0.5">{item.hint}</div>
                    </button>
                  );
                })}
              </div>
            </div>

            {ingestError && (
              <div className="mt-3 bg-rose-950/50 border border-rose-800/70 text-rose-200 text-xs rounded-xl px-3.5 py-2.5">
                {ingestError}
              </div>
            )}

            {ingestInfo && !ingesting && (
              <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-400 bg-slate-950/60 border border-slate-800/80 rounded-xl px-3.5 py-2">
                <span>
                  Revision <strong className="font-mono text-slate-200">#{ingestInfo.revision_id}</strong>
                </span>
                <span>·</span>
                <span>
                  <strong className="text-slate-200">{ingestInfo.parent_chunks_count}</strong> parent
                  sections / <strong className="text-slate-200">{ingestInfo.child_chunks_count}</strong>{" "}
                  child chunks
                </span>
                {ingestInfo.linked_articles_ingested.length > 0 && (
                  <>
                    <span>·</span>
                    <span>
                      Linked:{" "}
                      <strong className="text-indigo-300">
                        {ingestInfo.linked_articles_ingested.join(", ")}
                      </strong>
                    </span>
                  </>
                )}
              </div>
            )}
          </div>

          {/* Step 2: Ask a Grounded Question */}
          <form
            onSubmit={handleAsk}
            className="bg-slate-900/70 border border-slate-800/90 rounded-2xl p-5 shadow-xl shadow-black/20"
          >
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2">
                <span className="h-5 w-5 rounded-full bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 text-xs font-mono flex items-center justify-center">
                  2
                </span>
                <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Ask a Grounded Question
                </h2>
              </div>
              {ingestInfo && (
                <span className="text-[11px] font-mono text-slate-500">
                  Scoped to: {ingestInfo.topic}
                </span>
              )}
            </div>

            <div className="flex gap-2.5">
              <input
                type="text"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Ask a question about the indexed article..."
                className="flex-1 bg-slate-950/90 border border-slate-700/80 rounded-xl px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-emerald-500 focus:ring-2 focus:ring-emerald-500/20 transition"
              />
              <button
                type="submit"
                disabled={asking || !question.trim()}
                className="bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-sm font-semibold px-6 py-2.5 rounded-xl shadow-lg shadow-emerald-600/20 transition cursor-pointer"
              >
                {asking ? "Thinking..." : "Ask"}
              </button>
            </div>

            {/* Suggested prompts */}
            <div className="flex flex-wrap items-center gap-1.5 mt-3">
              <span className="text-[11px] text-slate-500 mr-1">Try:</span>
              {activeSuggestions.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  disabled={asking}
                  onClick={() => void runQuestion(prompt)}
                  className="text-[11px] bg-slate-950/80 hover:bg-slate-800 border border-slate-800 text-slate-300 px-2.5 py-1 rounded-lg transition cursor-pointer"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </form>

          {/* Grounded Response Card */}
          {(answer || asking) && (
            <div className="bg-slate-900/80 border border-slate-800 rounded-2xl p-5 shadow-xl shadow-black/20 space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Grounded Response
                </span>
                {diagnostics?.abstained ? (
                  <span className="text-[11px] font-mono bg-amber-500/15 text-amber-300 border border-amber-500/40 px-2.5 py-0.5 rounded-full">
                    ABSTENTION GATE TRIGGERED
                  </span>
                ) : (
                  citations.length > 0 && (
                    <span className="text-[11px] font-mono bg-emerald-500/15 text-emerald-300 border border-emerald-500/40 px-2.5 py-0.5 rounded-full">
                      VERIFIED GROUNDING
                    </span>
                  )
                )}
              </div>

              <div className="text-[15px] leading-7 text-slate-100 whitespace-pre-wrap">
                {answer ? (
                  renderAnswerWithBadges(answer)
                ) : (
                  <span className="text-slate-400 animate-pulse">
                    Retrieving hybrid candidates &amp; scoring with Cohere Rerank 3.5...
                  </span>
                )}
              </div>

              {citations.length > 0 && (
                <div className="pt-4 border-t border-slate-800/80">
                  <p className="text-xs font-medium text-slate-400 mb-2.5">
                    Citation Verification Audit (click to highlight source passage):
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {citations.map((cit) => {
                      const isSelected = highlightedId === cit.parent_id;
                      return (
                        <button
                          key={cit.tag}
                          type="button"
                          onClick={() => setHighlightedId(cit.parent_id)}
                          className={`text-xs px-3 py-1.5 rounded-xl border text-left transition cursor-pointer ${
                            isSelected
                              ? "ring-2 ring-indigo-400 border-indigo-400 bg-indigo-950/60 text-white"
                              : cit.verified
                              ? "bg-emerald-950/40 border-emerald-700/60 text-emerald-200 hover:bg-emerald-900/50"
                              : "bg-rose-950/40 border-rose-700/60 text-rose-200"
                          }`}
                        >
                          <span className="font-mono font-bold">[{cit.tag}]</span>{" "}
                          <span className="font-medium">{cit.section}</span> ·{" "}
                          <span className="font-mono">
                            {cit.verified
                              ? `✓ ${(cit.support_ratio * 100).toFixed(0)}%`
                              : "⚠ low overlap"}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          )}
        </section>

        {/* Right Column: Retrieval & Reranker Diagnostics */}
        <aside className="lg:col-span-5 flex flex-col gap-4">
          <div className="bg-slate-900/60 border border-slate-800/90 rounded-2xl p-5 flex flex-col gap-4">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Retrieval &amp; Reranker Diagnostics
              </h2>
              {totalMs !== null && (
                <span className="text-xs font-mono bg-indigo-500/15 text-indigo-300 px-2.5 py-0.5 rounded-full">
                  End-to-end: {totalMs.toFixed(0)} ms
                </span>
              )}
            </div>

            {!diagnostics ? (
              <div className="border border-dashed border-slate-800 rounded-xl p-8 text-center space-y-2">
                <p className="text-xs font-medium text-slate-400">No retrieval telemetry yet</p>
                <p className="text-xs text-slate-500 leading-relaxed">
                  Index a Wikipedia topic on the left and ask a question to inspect Hybrid RRF fusion
                  scores, Cohere Rerank 3.5 confidence, abstinence gating, and parent passages.
                </p>
              </div>
            ) : (
              <>
                {/* Latency & Top Confidence Cards */}
                <div className="grid grid-cols-3 gap-2.5">
                  <div className="bg-slate-950/80 border border-slate-800 rounded-xl p-3">
                    <div className="text-[11px] text-slate-400">Hybrid RRF</div>
                    <div className="text-sm font-mono font-bold text-white mt-1">
                      {diagnostics.retrieval_ms.toFixed(1)} ms
                    </div>
                  </div>
                  <div className="bg-slate-950/80 border border-slate-800 rounded-xl p-3">
                    <div className="text-[11px] text-slate-400">Rerank 3.5</div>
                    <div className="text-sm font-mono font-bold text-white mt-1">
                      {diagnostics.rerank_ms.toFixed(1)} ms
                    </div>
                  </div>
                  <div className="bg-slate-950/80 border border-slate-800 rounded-xl p-3">
                    <div className="text-[11px] text-slate-400">Top Confidence</div>
                    <div
                      className={`text-sm font-mono font-bold mt-1 ${
                        diagnostics.abstained ? "text-amber-400" : "text-emerald-400"
                      }`}
                    >
                      {(diagnostics.top_rerank_score * 100).toFixed(1)}%
                    </div>
                  </div>
                </div>

                {/* Ranked Candidate Passages */}
                <div className="space-y-3 max-h-[640px] overflow-y-auto pr-1">
                  {diagnostics.candidates.map((cand, idx) => {
                    const isSelected = highlightedId === cand.parent_id;
                    const isExpanded = !!expandedChunks[cand.parent_id];
                    const scorePct = Math.max(0, Math.min(100, cand.rerank_score * 100));

                    return (
                      <div
                        key={cand.parent_id}
                        className={`bg-slate-950/80 border rounded-xl p-3.5 transition ${
                          isSelected
                            ? "border-indigo-500 ring-2 ring-indigo-500/30 bg-indigo-950/20"
                            : "border-slate-800/90 hover:border-slate-700"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2 mb-1.5">
                          <span className="text-xs font-mono font-bold text-indigo-300 leading-snug">
                            [C{idx + 1}] {cand.heading_path.join(" › ")}
                          </span>
                          <a
                            href={cand.url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-[11px] text-slate-500 hover:text-indigo-300 shrink-0"
                          >
                            Wiki ↗
                          </a>
                        </div>

                        {/* Confidence bar */}
                        <div className="mb-2.5">
                          <div className="flex justify-between text-[11px] font-mono text-slate-400 mb-1">
                            <span>
                              Rerank:{" "}
                              <strong className="text-emerald-300">
                                {cand.rerank_score.toFixed(4)}
                              </strong>
                            </span>
                            <span>RRF: {cand.rrf_score.toFixed(4)}</span>
                          </div>
                          <div className="h-1.5 w-full bg-slate-800 rounded-full overflow-hidden">
                            <div
                              className={`h-full rounded-full ${
                                scorePct >= 50
                                  ? "bg-emerald-400"
                                  : scorePct >= 25
                                  ? "bg-indigo-400"
                                  : "bg-amber-400"
                              }`}
                              style={{ width: `${scorePct}%` }}
                            />
                          </div>
                        </div>

                        <p
                          className={`text-xs text-slate-300 leading-relaxed ${
                            isExpanded ? "" : "line-clamp-4"
                          }`}
                        >
                          {cand.text}
                        </p>

                        {cand.text.length > 260 && (
                          <button
                            type="button"
                            onClick={() => toggleChunkExpand(cand.parent_id)}
                            className="mt-2 text-[11px] font-medium text-indigo-400 hover:text-indigo-300 cursor-pointer"
                          >
                            {isExpanded ? "Show less" : "Read full parent section"}
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              </>
            )}
          </div>
        </aside>
      </main>
    </div>
  );
}