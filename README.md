# WikiLens

A parent-child Wikipedia retrieval-augmented generation (RAG) engine built with FastAPI, Qdrant, Cohere Rerank 3.5, and Next.js.

**Live Demo:** `https://wikilens.vercel.app` *(replace with your Vercel deployment URL)*  
**Backend API Docs:** `https://wikilens-api.onrender.com/docs`

---

## What It Does

WikiLens lets you index any live Wikipedia article (along with optional linked articles from the lead section) into a hybrid vector store and ask grounded questions against it. Rather than returning opaque black-box answers, the interface streams the response token by token alongside:

- **Parent-child retrieval diagnostics** showing both Reciprocal Rank Fusion (RRF) scores and Cohere Rerank 3.5 cross-encoder confidence scores.
- **An abstention gate** that refuses to answer when the top reranked passage falls below a minimum confidence threshold, reducing unsupported hallucinations.
- **Deterministic citation verification** that checks each `[C#]` tag in the generated answer against its source passage using lexical n-gram overlap.

---

## Why I Chose This Project

Most introductory RAG demos embed flat 500-token chunks, run a single cosine similarity search, and pass the top results straight to an LLM. In practice, that pattern fails in three predictable ways:

1. **Fragmented context:** Small chunks match keywords well during vector search, but strip away the surrounding section context the language model needs to answer accurately.
2. **Exact-term misses:** Pure dense embeddings often struggle with proper nouns, mission codes (such as `Program Alarm 1202`), dates, and specific technical identifiers.
3. **Confident hallucinations:** When a user asks a question that is not covered by the indexed documents, standard pipelines still force the LLM to generate a plausible-sounding answer.

I wanted to build an end-to-end system that tackles all three failure modes directly while exposing the retrieval telemetry in the UI so you can see *why* a passage was selected or rejected.

---

## How I Built It

### 1. Structure-Aware Ingestion & Parent-Child Chunking
- **`MediaWikiClient` (`backend/app/ingestion/wiki_client.py`):** Fetches parsed article HTML, revision IDs, categories, and main-namespace links via the MediaWiki API with exponential backoff and `Retry-After` handling. If an exact title returns `missingtitle` (for instance, due to a spelling mistake like `Manchester Unted`), the client falls back to MediaWiki's `action=opensearch` endpoint to resolve the closest canonical article before parsing.
- **`HierarchicalChunker` (`backend/app/ingestion/chunker.py`):** Strips navigation boxes, infoboxes, and reference lists, converts HTML `wikitable` elements into clean Markdown tables, and splits articles along `h2`/`h3`/`h4` heading hierarchies into **parent sections**. Each parent is further divided into overlapping **child chunks** prefixed with breadcrumb metadata (`[Article: ... | Section: ...]`).

### 2. Two-Stage Hybrid Retrieval & Cross-Encoder Reranking
- **Stage 1 — Hybrid RRF (`backend/app/retrieval/qdrant_store.py`):** Child chunks are indexed into Qdrant with both dense semantic vectors (`BAAI/bge-small-en-v1.5` via FastEmbed) and sparse lexical vectors (`Qdrant/bm25`). Queries run both searches in parallel, fuse the rankings with Reciprocal Rank Fusion, and map winning child chunks back to their full parent sections.
- **Stage 2 — Reranking & Abstention Gate (`backend/app/retrieval/reranker.py`):** Candidate parent sections are scored by Cohere `rerank-v3.5`. If the highest rerank score falls below `RERANK_CONFIDENCE_THRESHOLD`, the pipeline short-circuits and returns an explicit abstention message without calling the generative model.

### 3. Contextualised Queries & Deterministic Citation Verification
- **Pronoun & Short-Query Expansion (`backend/app/generation/query_context.py`):** Follow-up questions like *"What year was it?"* or *"Where do they play?"* lose entity context when embedded in isolation. When a query is short or contains referential pronouns, WikiLens prepends the active indexed topic (`Regarding Manchester United F.C.: Where do they play?`) for retrieval and reranking while keeping the original phrasing for generation.
- **Deterministic Verifier (`backend/app/generation/verifier.py`):** After Cohere streams the grounded response, each `[C#]` citation is checked against its referenced parent section to verify that the cited text supports the claim.

### 4. Full-Stack Deployment
- **Backend:** FastAPI + Python 3.12 packaged in a multi-stage Docker image (pre-warming FastEmbed ONNX weights at build time for faster cold starts) and deployed on Render.
- **Frontend:** Next.js (App Router, TypeScript, Tailwind CSS) deployed on Vercel, consuming Server-Sent Events (SSE) from `/api/v1/chat/stream`.

---

## Challenges & How I Solved Them

- **Cold-start latency & memory footprint on free-tier containers:** Downloading FastEmbed ONNX models on the first request caused slow startup times and memory spikes on Render's 512 MB instances. Moving model initialisation into the `Dockerfile` build step baked the weights into the image layer and kept runtime startup fast and predictable.
- **Cross-origin preflight failures between Vercel and Render:** Deploying the frontend on `.vercel.app` initially triggered `400 Bad Request` responses on `OPTIONS /api/v1/ingest`. Configuring `CORSMiddleware` with `allow_origin_regex=r"https://.*\.vercel\.app"` alongside local development origins resolved preflight routing cleanly.
- **Pronoun-heavy queries tripping the abstention gate:** Queries such as *"Where do they play?"* initially scored around `0.31` on the cross-encoder because `"they"` lacked an explicit entity anchor, triggering false abstentions. Adding lightweight topic contextualisation before retrieval lifted the top rerank score on that query from `0.3110` to `0.9226`.
- **Misspelled user inputs:** Typing `"Manchester Unted"` initially returned a `404` from MediaWiki's `action=parse` endpoint. Adding an automatic `action=opensearch` fallback resolved common typos without extra user steps.

---

## Final Features

- **Live Wikipedia Graph Indexing:** Ingest any Wikipedia topic on demand by revision ID, with optional crawling of linked lead articles and in-memory revision caching.
- **Typo-Tolerant Title Resolution:** Automatically resolves misspelled or partial article titles via MediaWiki OpenSearch.
- **Parent-Child Hybrid Search:** Combines dense semantic vectors and BM25 sparse vectors via Qdrant RRF, returning full parent sections for generation.
- **Cohere Rerank 3.5 & Abstention Gate:** Cross-encoder rescoring with configurable confidence gating to reduce out-of-domain hallucinations.
- **Streaming SSE & Citation Audit:** Token-by-token streaming answers with clickable `[C#]` badges and lexical overlap verification scores.
- **Live Diagnostics Drawer:** Real-time breakdown of hybrid retrieval latency, reranker latency, RRF scores, cross-encoder confidence bars, and expandable parent passages.

---

## How to Use It

### Using the Hosted App
1. Open the live Vercel deployment URL.
2. Enter any Wikipedia topic (or select one of the quick presets such as **Apollo 11** or **Manchester United**), choose how many linked lead articles to crawl, and click **Index Topic**.
3. Type a question in **Ask a Grounded Question** and click **Ask**.
4. Inspect the streamed answer, click any `[C#]` badge to highlight its parent passage in the right-hand drawer, and review the RRF and Cohere Rerank 3.5 scores.

### Running Locally

#### Prerequisites
- Python 3.12+
- Node.js 20+
- A [Cohere API key](https://dashboard.cohere.com/)

#### 1. Start the FastAPI Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
Create backend/.env:
```

Code snippet
COHERE_API_KEY=your_cohere_api_key_here
WIKIPEDIA_USER_AGENT=WikiLens/0.1 (your-email@example.com)
Run the API server:

Bash
uvicorn app.main:app --reload --port 8000
2. Start the Next.js Frontend
Bash
cd frontend
npm install
npm run dev
Open http://localhost:3000 in your browser.

3. Run Quality Checks & Tests
Bash
cd backend
ruff check app tests
mypy app --ignore-missing-imports
pytest -v