"""
dma_server.py — FastAPI server with WebSocket streaming + PDF ingestion.
Uses llama_cpp for local Gemma 4 inference.

Architecture:
  - WebSocket /ws/chat  → real-time token streaming, tool interception
  - POST /ingest        → PDF/text file ingestion into LanceDB
  - POST /query/docs    → direct vector search
  - GET  /health        → server status
"""

from __future__ import annotations

import datetime
import json
import os
import re
import sqlite3
import uuid
import secrets
import hashlib
from contextlib import asynccontextmanager
from typing import Optional

import fitz  # PyMuPDF
import numpy as np
import pandas as pd
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect, Request, Response, Cookie
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer

import lancedb
from llama_cpp import Llama

# ════════════════════════════════════════════════════════════════════════════
# CONFIG
# ════════════════════════════════════════════════════════════════════════════

MODEL_PATH    = os.environ.get("DMA_MODEL", os.path.expanduser("~/tools/models/gemma/gemma-4-e2b-it-Q8_0.gguf"))
EMBED_MODEL   = "all-MiniLM-L6-v2"
DB_PATH       = "./server_lancedb"
SQLITE_PATH   = "./dma_chats.db"
DOC_TABLE     = "documents"
SESSION_TABLE = "sessions"
CHUNK_SIZE    = 400
CHUNK_OVERLAP = 80
MAX_CONTEXT_K = 5
MAX_TOKENS    = 2048

RE_QUERY = re.compile(r"<query([^>]*)>(.*?)</query>", re.DOTALL)
RE_WRITE = re.compile(r"<write([^>]*)>(.*?)</write>", re.DOTALL)

def parse_query_attrs(attr_str: str) -> tuple[int, int, str]:
    """Parse n, skip, and file from a query tag attribute string. Returns (top_k, offset, file)."""
    try:
        m_n = re.search(r'n="(\d+)"', attr_str)
        n = int(m_n.group(1)) if m_n and m_n.lastindex else MAX_CONTEXT_K
        
        m_s = re.search(r'skip="(\d+)"', attr_str)
        skip = int(m_s.group(1)) if m_s and m_s.lastindex else 0

        m_f = re.search(r'file="([^"]+)"', attr_str)
        file_filter = m_f.group(1) if m_f and m_f.lastindex else ""
        
        return n, skip, file_filter
    except Exception:
        return MAX_CONTEXT_K, 0, ""

# Strip structural XML tags and Gemma-specific special tokens (e.g. <channel|>)
# from stream tokens before forwarding to the client.
STRIP_STREAM_RE = re.compile(
    r'</?(?:think|query|write|response)>'  # complete structural tags
    r'|<[a-z_]+\|>'                        # Gemma special tokens: <channel|>, <eos|>, …
)

# ════════════════════════════════════════════════════════════════════════════
# SQLITE CHAT STORE
# ════════════════════════════════════════════════════════════════════════════

def _get_sqlite() -> sqlite3.Connection:
    con = sqlite3.connect(SQLITE_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS auth_sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            expires_at DATETIME NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS chats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            messages TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """)
    con.commit()
    return con

# Module-level connection (single-threaded FastAPI is fine)
_sqlite_con: Optional[sqlite3.Connection] = None

def get_sqlite() -> sqlite3.Connection:
    global _sqlite_con
    if _sqlite_con is None:
        _sqlite_con = _get_sqlite()
    return _sqlite_con

# ════════════════════════════════════════════════════════════════════════════
# GLOBALS
# ════════════════════════════════════════════════════════════════════════════

llm: Optional[Llama] = None

# ════════════════════════════════════════════════════════════════════════════
# VECTOR STORE (same as server.py / chat.py)
# ════════════════════════════════════════════════════════════════════════════

class VectorStore:
    def __init__(self):
        self.db = lancedb.connect(DB_PATH)
        self.embedder = SentenceTransformer(EMBED_MODEL)
        self.doc_table     = self._ensure_table(DOC_TABLE)
        self.session_table = self._ensure_table(SESSION_TABLE)

    def _ensure_table(self, name: str):
        if name in self.db.table_names():
            return self.db.open_table(name)
        dummy = self._embed("__init__")
        df = pd.DataFrame([{
            "vector": dummy.tolist(), "text": "__init__",
            "source": "system", "meta": "{}",
            "ts": datetime.datetime.now().isoformat(),
        }])
        return self.db.create_table(name, data=df)

    def _embed(self, text: str) -> np.ndarray:
        return self.embedder.encode(text, normalize_embeddings=True)

    def ingest_chunks(self, chunks: list[dict]):
        rows = []
        for c in chunks:
            vec = self._embed(c["text"])
            rows.append({
                "vector": vec.tolist(), "text": c["text"],
                "source": c.get("source", ""), "meta": json.dumps(c.get("meta", {})),
                "ts": datetime.datetime.now().isoformat(),
            })
        if rows:
            self.doc_table.add(pd.DataFrame(rows))
        return len(rows)

    def query_docs(self, text: str, session_id: str, top_k: int = MAX_CONTEXT_K, offset: int = 0, file_filter: str = "") -> str:
        vec = self._embed(text)
        try:
            # Fetch more than needed, then deduplicate by text content and filter by scope
            df = self.doc_table.search(vec.tolist()).limit(max(top_k * 5, 50)).to_pandas()
            df = df[df["text"] != "__init__"]
            if df.empty:
                return "No relevant documents found."
            
            def is_allowed(meta_str):
                try:
                    m = json.loads(meta_str)
                    return m.get("scope", "global") in ("global", session_id)
                except:
                    return True
                    
            df = df[df["meta"].apply(is_allowed)]
            if file_filter:
                df = df[df["source"] == file_filter]
                if df.empty:
                    return f"No chunks found in file '{file_filter}'."
            
            seen, rows = set(), []
            for _, r in df.iterrows():
                key = r["text"][:80]
                if key not in seen:
                    seen.add(key)
                    rows.append(r)
            rows = rows[offset : offset + top_k]  # apply skip then limit
            if not rows:
                return "No more chunks at this offset."
            return "\n---\n".join(f"[{r['source']}] {r['text']}" for r in rows)
        except Exception as e:
            return f"Query error: {e}"

    def write_session(self, text: str, session_id: str, is_global: bool = False) -> str:
        vec = self._embed(text)
        scope = "global" if is_global else session_id
        df = pd.DataFrame([{
            "vector": vec.tolist(), "text": text,
            "source": f"memory:{scope}",
            "meta": json.dumps({"scope": scope}),
            "ts": datetime.datetime.now().isoformat(),
        }])
        self.session_table.add(df)
        return f"Saved to memory: \"{text[:60]}{'…' if len(text)>60 else ''}\""

    def query_session(self, text: str, session_id: str, top_k: int = 3) -> str:
        vec = self._embed(text)
        try:
            df = self.session_table.search(vec.tolist()).limit(max(top_k + 10, 20)).to_pandas()
            df = df[df["text"] != "__init__"]
            if df.empty:
                return "No session memory found."
            
            def is_allowed(meta_str):
                try:
                    m = json.loads(meta_str)
                    return m.get("scope", "global") in ("global", session_id)
                except:
                    return False
                    
            df = df[df["meta"].apply(is_allowed)]
            if df.empty:
                return "No session memory found."
            return "\n".join(f"[memory] {r['text']}" for _, r in df.head(top_k).iterrows())
        except Exception as e:
            return f"Session query error: {e}"

    def get_docs(self, session_id: str) -> list[dict]:
        try:
            df = self.doc_table.to_pandas()
            df = df[df["text"] != "__init__"]
            if df.empty:
                return []
            
            def get_scope(meta_str):
                try:
                    return json.loads(meta_str).get("scope", "global")
                except:
                    return "global"
            
            df["scope"] = df["meta"].apply(get_scope)
            df = df[df["scope"].isin(["global", session_id])]
            
            docs = []
            for source, group in df.groupby("source"):
                if not source:
                    continue
                # Assuming first chunk's ts is upload time; approximate size by chars
                ts = group["ts"].min()
                chars = sum(len(str(t)) for t in group["text"])
                docs.append({
                    "id": source,
                    "name": source,
                    "size": chars,  # bytes approximation
                    "chunks": len(group),
                    "uploadedAt": ts[:10] if isinstance(ts, str) else str(ts)[:10],
                    "status": "ready",
                    "scope": group["scope"].iloc[0]
                })
            return sorted(docs, key=lambda d: d["uploadedAt"], reverse=True)
        except Exception as e:
            print("Error getting docs:", e)
            return []

    def query_all(self, text: str, session_id: str, top_k: int = MAX_CONTEXT_K, offset: int = 0, file_filter: str = "") -> str:
        docs    = self.query_docs(text, session_id, top_k=top_k, offset=offset, file_filter=file_filter)
        session = self.query_session(text, session_id)
        parts   = []
        if docs    != "No relevant documents found." and docs != "No more chunks at this offset.": parts.append(f"=== Documents ===\n{docs}")
        if session != "No session memory found.":     parts.append(f"=== Session ===\n{session}")
        return "\n\n".join(parts) if parts else "No relevant context found."


# ════════════════════════════════════════════════════════════════════════════
# PDF / TEXT HELPERS
# ════════════════════════════════════════════════════════════════════════════

def extract_text_from_pdf(data: bytes) -> str:
    doc = fitz.open(stream=data, filetype="pdf")
    return "\n".join(page.get_text() for page in doc)

def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    chunks, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        chunks.append(text[start:end].strip())
        if end == len(text): break
        start += size - overlap
    return [c for c in chunks if len(c) > 30]


# ════════════════════════════════════════════════════════════════════════════
# SYSTEM PROMPT
# ════════════════════════════════════════════════════════════════════════════

SYSTEM_PROMPT = """\
You are an AI assistant with access to a document database and persistent session memory.

TOOLS:
- <query>search phrase</query>  — search the document database + session memory. Returns up to 5 relevant text chunks.
- <write>text</write>           — save a note to session memory for future reference.

RULES:
1. THINK first. Use <think>...</think> to reason before acting. Think about what you already know, what you still need, and which query will best uncover it.
2. One tool call at a time. After each </query> or </write>, stop and wait for the <response>...</response> result before continuing.
3. Place ALL tool tags OUTSIDE of <think> blocks.
4. Attached Files: If the user message starts with [Attached files: filename.ext], you MUST restrict your queries to that specific file using the file attribute. Example: <query file="filename.ext">search phrase</query>
5. Multi-hop: For complex tasks (summarize, explain, compare), issue MULTIPLE queries targeting different aspects. Do not stop after one query. Reason about gaps and keep querying until you have enough coverage.
6. Pagination & Filtering: Each query returns 5 chunks by default. Control this with attributes:
   - <query n="10">term</query>          — retrieve 10 chunks
   - <query n="5" skip="5">term</query>  — skip the first 5 results, get the next 5
   - <query file="docs.pdf">term</query> — restrict search to a specific file
   Use skip to page through a document: skip=0 → first page, skip=5 → second page, etc.
7. Cleanup: Your <think> and tool blocks are purged from future history. Only your final answer persists.

MULTI-HOP PATTERN (follow this for document tasks):
<think>What does the user want? What searches cover it? I'll plan multiple queries.</think>
<query>first aspect of the topic</query>
<response>...chunks...</response>
<think>I have X. I still need Y and Z. Next query should target Y.</think>
<query>second aspect of the topic</query>
<response>...chunks...</response>
<think>Now I have enough. Let me synthesize.</think>
Final answer synthesizing all retrieved information.

EXAMPLE — Answer a question about a newly attached file:
User: [Attached files: doc.pdf]
Summarize the document.
<think>The user attached doc.pdf and wants a summary. I'll issue multiple queries restricted to doc.pdf.</think>
<query file="doc.pdf">overview introduction purpose</query>
<response>[doc.pdf] This is a guide for developers...</response>
<think>Got the intro. Now I need the main content sections.</think>
<query file="doc.pdf">main sections architecture standards</query>
<response>[doc.pdf] Engineering standards section...</response>
<think>Good. Let me get conclusions or any remaining topics.</think>
<query file="doc.pdf">conclusions summary key takeaways</query>
<response>[doc.pdf] ...</response>
<think>I now have enough across intro, body, and conclusions to write a full summary.</think>
Here is a summary of the document: ..."""



# ════════════════════════════════════════════════════════════════════════════
# HISTORY CLEANUP
# ════════════════════════════════════════════════════════════════════════════

def strip_think(raw: str) -> str:
    """Removes all metadata blocks, leaving only the conversational answer."""
    # Remove all XML-style blocks used by the engine
    text = raw
    for tag in ["think", "query", "write", "response"]:
        text = re.sub(f"<{tag}[^>]*>[\\s\\S]*?</{tag}>", "", text)
    # Also remove any dangling partial tags just in case
    text = re.sub(r"<(think|query|write|response)[^>]*>[\s\S]*", "", text)
    return text.strip()


# ════════════════════════════════════════════════════════════════════════════
# WEBSOCKET STREAMING ENGINE
# ════════════════════════════════════════════════════════════════════════════
#
# Same architecture as chat.py:
#   - create_chat_completion(stream=True) for token-by-token output
#   - Rolling-buffer tool tag detection
#   - On tool hit: execute, inject <response>, resume via assistant prefill
#   - No threads, no asyncio bridging — direct sync calls in the ws handler

session_histories: dict[str, list[dict]] = {}


async def handle_chat(ws: WebSocket, store: VectorStore, message: str, session_id: str):
    """
    Stream tokens over WebSocket. Each message is JSON:
      { "type": "thinking"|"answer"|"query"|"write"|"tool_result"|"done"|"error",
        "text": "..." }
    """
    if llm is None or store is None:
        print("❌ Error: Global components not ready.")
        await ws.send_json({"type": "error", "text": "Global components not ready."})
        return

    print(f"📡 [Session {session_id}] New message: {message[:50]}...")
    history = session_histories.setdefault(session_id, [])

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend(history)
    messages.append({"role": "user", "content": message})

    full_output = ""
    last_processed_idx = 0

    async def do_stream(msgs: list[dict], depth: int = 0):
        nonlocal full_output, last_processed_idx

        if depth > 8: # slightly higher depth for complex multi-hop
            return

        stream = llm.create_chat_completion(
            messages=msgs,
            max_tokens=MAX_TOKENS,
            temperature=0.2, # lower temp for better tool follow
            stream=True,
        )

        for chunk in stream:
            delta = chunk["choices"][0].get("delta", {})
            token = delta.get("content", "")
            if not token:
                continue

            full_output += token

            # Regex for all full structural tags
            TAGS_RE = re.compile(r'<(/?)(?:think|query|write|response)(?:\s[^>]*)?>')
            # Regex for a partial tag at the end of text — includes a lone '<' 
            PARTIAL_TAG_RE = re.compile(r'<(?:[/a-z][^>]*)?$')
            
            # 1. Substring that is "safe" to process (won't split a tag)
            safe_len = len(full_output)
            m_partial = PARTIAL_TAG_RE.search(full_output)
            if m_partial:
                prefix = m_partial.group(0)
                # A partial tag is dangerous if it could still complete into a known tag
                KNOWN_TAGS = ["<think>", "</think>", "<query", "</query>",
                              "<write", "</write>", "<response>", "</response>"]
                if any(tag.startswith(prefix) for tag in KNOWN_TAGS):
                    safe_len = m_partial.start()
            
            if safe_len <= last_processed_idx:
                continue
                
            safe_text = full_output[:safe_len]
            tags = list(TAGS_RE.finditer(safe_text))
            
            def get_block_type(idx):
                latest_tag = None
                # First check if idx is exactly inside a tag
                for t in tags:
                    if t.start() <= idx < t.end():
                        tag_m = re.match(r'</?([a-z]+)', t.group(0))
                        tag_n = tag_m.group(1) if tag_m and tag_m.lastindex else "answer"
                        return "thinking" if tag_n == "think" else tag_n
                        
                # Otherwise, find the latest tag that finished before or at idx
                for t in tags:
                    if t.end() <= idx + 1:
                        latest_tag = t
                if not latest_tag or latest_tag.group(1) == "/":
                    return "answer"
                tag_name_match = re.match(r'</?([a-z]+)', latest_tag.group(0))
                tag_name = tag_name_match.group(1) if tag_name_match and tag_name_match.lastindex else "answer"
                return "thinking" if tag_name == "think" else tag_name
                
            cursor = last_processed_idx
            while cursor < safe_len:
                next_tag = None
                for t in tags:
                    if t.start() >= cursor:
                        next_tag = t
                        break
                
                end_idx = next_tag.start() if next_tag else safe_len
                if end_idx > cursor:
                    text_chunk = safe_text[cursor:end_idx]
                    b_type = get_block_type(cursor)
                    # Strip Gemma special tokens if any leaked inside a block
                    text_chunk = re.sub(r'<[a-z_]+\|>', '', text_chunk)
                    
                    if text_chunk and b_type in ("thinking", "answer", "query", "write"):
                        if text_chunk.strip() or text_chunk.isspace():
                            await ws.send_json({"type": b_type, "text": text_chunk})
                
                if next_tag:
                    # For query/write tags: send the tag markup itself so frontend
                    # accumulates full <query>...</query> in msg.content for button parsing
                    tag_text = next_tag.group(0)
                    tag_name_m = re.match(r'</?([a-z]+)', tag_text)
                    tag_name_str = tag_name_m.group(1) if tag_name_m else ""
                    if tag_name_str in ("query", "write"):
                        await ws.send_json({"type": tag_name_str, "text": tag_text})
                    cursor = next_tag.end()
                else:
                    cursor = safe_len

            last_processed_idx = safe_len

            # ── Tool detection ──
            window = full_output[-500:]
            injected = False

            for tool_name, pattern in [("query", RE_QUERY), ("write", RE_WRITE)]:
                m = pattern.search(window)
                if not m:
                    continue
                window_start = len(full_output) - len(window)
                match_end    = window_start + m.end()
                after        = full_output[match_end:]
                if "<response>" in after:
                    continue  # already answered

                attr_str  = m.group(1) if m.lastindex and m.lastindex >= 1 else ""
                arg       = m.group(2).strip() if m.lastindex and m.lastindex >= 2 else ""
                top_k, offset, file_filter = parse_query_attrs(attr_str)
                print(f"🛠️  [Session {session_id}] Tool triggered: {tool_name}('{arg[:30]}...', n={top_k}, skip={offset}, file='{file_filter}')")
                if tool_name == "query":
                    result = store.query_all(arg, session_id, top_k=top_k, offset=offset, file_filter=file_filter)
                else:
                    is_global = 'global="true"' in attr_str
                    result = store.write_session(arg, session_id, is_global=is_global)

                print(f"✅ [Session {session_id}] Tool result: {str(result)[:50]}...")
                injection = f"\n<response>{result}</response>\n"
                full_output += injection
                await ws.send_json({"type": "tool_result", "text": result})
                injected = True
                break

            if injected:
                # Resume with accumulated text as assistant prefill
                resume_msgs = list(msgs) + [{"role": "assistant", "content": full_output}]
                await do_stream(resume_msgs, depth + 1)
                return

    try:
        await do_stream(messages)
    except WebSocketDisconnect:
        print(f"⏹️  [Session {session_id}] Client disconnected (stopped)")
        # Save whatever was generated so far
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"⚠️  [Session {session_id}] Error in stream: {e}")
        try:
            await ws.send_json({"type": "error", "text": str(e)})
        except Exception:
            pass  # WS already closed

    try:
        prompt_txt = " ".join([m["content"] for m in messages]) + " " + full_output
        token_count = len(llm.tokenize(prompt_txt.encode("utf-8"))) if llm else 0
        n_ctx = llm._n_ctx if llm else 4096
    except Exception:
        token_count = 0
        n_ctx = 4096

    try:
        await ws.send_json({"type": "done", "text": "", "meta": {"tokens": token_count, "max_tokens": n_ctx}})
    except Exception:
        pass  # WS already closed (user hit stop)

    # Save to history
    clean = strip_think(full_output)
    print(f"🏁 [Session {session_id}] Turn complete. Answer length: {len(clean)}")
    history.append({"role": "user",      "content": message})
    history.append({"role": "assistant", "content": clean})
    if len(history) > 40:
        session_histories[session_id] = history[-40:]


# ════════════════════════════════════════════════════════════════════════════
# FASTAPI APP
# ════════════════════════════════════════════════════════════════════════════

store: Optional[VectorStore] = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global store, llm
    print("🚀  Loading Gemma 4 via llama_cpp…")
    llm = Llama(
        model_path=MODEL_PATH,
        n_ctx=4096,
        n_gpu_layers=-1,
        verbose=False,
    )
    print(f"✅  Model loaded: {MODEL_PATH}")
    print("🚀  Loading embedder + LanceDB…")
    store = VectorStore()
    print(f"✅  VectorStore ready — {DB_PATH}")
    yield
    print("👋  Shutting down")

app = FastAPI(title="DMA Server", version="2.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ════════════════════════════════════════════════════════════════════════════
# ROUTES
# ════════════════════════════════════════════════════════════════════════════

@app.get("/health")
async def health():
    return {"status": "ok", "model": os.path.basename(MODEL_PATH), "db": DB_PATH}


@app.post("/ingest")
async def ingest_file(
    file: UploadFile = File(...),
    collection: str  = Form("documents"),
    session_id: str  = Form("global"),
):
    if not file.filename:
        raise HTTPException(400, "No filename")
    data  = await file.read()
    fname = file.filename.lower()
    if fname.endswith(".pdf"):
        text = extract_text_from_pdf(data)
    elif fname.endswith((".txt", ".md", ".csv", ".jsonl")):
        text = data.decode("utf-8", errors="replace")
    else:
        raise HTTPException(400, "Supported: PDF, TXT, MD, CSV, JSONL")
    chunks = chunk_text(text)
    chunk_dicts = [
        {"text": c, "source": file.filename, "meta": {"chunk": i, "collection": collection, "scope": session_id}}
        for i, c in enumerate(chunks)
    ]
    if store is None:
        raise HTTPException(503, "Store not ready")
    n = store.ingest_chunks(chunk_dicts)
    return {"filename": file.filename, "chars": len(text), "chunks": n}

@app.get("/api/docs")
async def get_docs(session_id: str = "global"):
    if store is None:
        raise HTTPException(503, "Store not ready")
    docs = store.get_docs(session_id)
    return {"docs": docs}


class QueryRequest(BaseModel):
    text:  str
    top_k: int = 5
    session_id: str = "global"

@app.post("/query/docs")
async def query_docs(req: QueryRequest):
    return {"results": store.query_docs(req.text, req.session_id, req.top_k)}


# ── Password Hashing ──────────────────────────────────────────────────────────
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    pw_hash = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 100000)
    return salt.hex() + ":" + pw_hash.hex()

def verify_password(password: str, hashed: str) -> bool:
    try:
        salt_hex, pw_hash_hex = hashed.split(":")
        salt = bytes.fromhex(salt_hex)
        pw_hash = bytes.fromhex(pw_hash_hex)
        new_hash = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 100000)
        return secrets.compare_digest(pw_hash, new_hash)
    except Exception:
        return False

# ── Auth Helpers ──────────────────────────────────────────────────────────────
def get_current_user(request: Request):
    token = request.cookies.get("token")
    if not token and "authorization" in request.headers:
        auth_header = request.headers["authorization"]
        if auth_header.startswith("Bearer "):
            token = auth_header.split(" ")[1]
    if not token:
        raise HTTPException(status_code=401, detail="Unauthorized")

    con = get_sqlite()
    row = con.execute(
        "SELECT u.id, u.username FROM auth_sessions s JOIN users u ON s.user_id = u.id WHERE s.token = ? AND s.expires_at > ?", 
        (token, datetime.datetime.now().isoformat())
    ).fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return {"id": row["id"], "username": row["username"]}

# ── Auth API ──────────────────────────────────────────────────────────────────
class AuthParam(BaseModel):
    username: str
    password: str

@app.post("/api/auth/register")
async def register(req: AuthParam):
    con = get_sqlite()
    try:
        cursor = con.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?) RETURNING id, username, created_at",
            (req.username, hash_password(req.password))
        )
        user = cursor.fetchone()
        con.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="Username already exists")
    return {"user": dict(user)}

@app.post("/api/auth/login")
async def login(req: AuthParam, response: Response):
    con = get_sqlite()
    user = con.execute("SELECT id, username, password_hash FROM users WHERE username = ?", (req.username,)).fetchone()
    if not user or not verify_password(req.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid username or password")
    
    token = secrets.token_urlsafe(32)
    expires = datetime.datetime.now() + datetime.timedelta(days=7)
    
    con.execute(
        "INSERT INTO auth_sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
        (token, user["id"], expires.isoformat())
    )
    con.commit()
    
    response.set_cookie(key="token", value=token, httponly=True, max_age=60*60*24*7, samesite="lax")
    return {"user": {"id": user["id"], "username": user["username"]}, "token": token}

@app.post("/api/auth/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get("token")
    if token:
        con = get_sqlite()
        con.execute("DELETE FROM auth_sessions WHERE token = ?", (token,))
        con.commit()
    response.delete_cookie("token")
    return {"success": True}

@app.get("/api/auth/me")
async def me(request: Request):
    user = get_current_user(request)
    return {"user": user}


# ── Chats API ──────────────────────────────────────────────────────────────────
@app.get("/api/chats")
async def get_chats(request: Request):
    user = get_current_user(request)
    con = get_sqlite()
    rows = con.execute("SELECT * FROM chats WHERE user_id = ? ORDER BY updated_at DESC", (user["id"],)).fetchall()
    chats = []
    for r in rows:
        c = dict(r)
        c["messages"] = json.loads(c["messages"])
        chats.append(c)
    return {"chats": chats}

class CreateChatParam(BaseModel):
    title: str
    messages: list = []

@app.post("/api/chats")
async def create_chat(req: CreateChatParam, request: Request):
    user = get_current_user(request)
    con = get_sqlite()
    cursor = con.execute(
        "INSERT INTO chats (user_id, title, messages) VALUES (?, ?, ?) RETURNING id, user_id, title, messages, created_at, updated_at",
        (user["id"], req.title, json.dumps(req.messages))
    )
    chat = dict(cursor.fetchone())
    chat["messages"] = json.loads(chat["messages"])
    con.commit()
    return {"chat": chat}

@app.get("/api/chats/{chat_id}")
async def get_chat(chat_id: int, request: Request):
    user = get_current_user(request)
    con = get_sqlite()
    row = con.execute("SELECT * FROM chats WHERE id = ? AND user_id = ?", (chat_id, user["id"])).fetchone()
    if not row:
        raise HTTPException(404, "Chat not found")
    chat = dict(row)
    chat["messages"] = json.loads(chat["messages"])
    return {"chat": chat}

class UpdateChatParam(BaseModel):
    messages: list
    title: Optional[str] = None

@app.put("/api/chats/{chat_id}")
async def update_chat(chat_id: int, req: UpdateChatParam, request: Request):
    user = get_current_user(request)
    con = get_sqlite()
    if req.title:
        cursor = con.execute(
            "UPDATE chats SET messages = ?, title = ?, updated_at = ? WHERE id = ? AND user_id = ? RETURNING *",
            (json.dumps(req.messages), req.title, datetime.datetime.now().isoformat(), chat_id, user["id"])
        )
    else:
        cursor = con.execute(
            "UPDATE chats SET messages = ?, updated_at = ? WHERE id = ? AND user_id = ? RETURNING *",
            (json.dumps(req.messages), datetime.datetime.now().isoformat(), chat_id, user["id"])
        )
    row = cursor.fetchone()
    if not row:
        raise HTTPException(404, "Chat not found")
    con.commit()
    chat = dict(row)
    chat["messages"] = json.loads(chat["messages"])
    return {"chat": chat}

@app.delete("/api/chats/{chat_id}")
async def delete_chat(chat_id: int, request: Request):
    user = get_current_user(request)
    con = get_sqlite()
    con.execute("DELETE FROM chats WHERE id = ? AND user_id = ?", (chat_id, user["id"]))
    con.commit()
    return {"success": True}


# ── WebSocket chat ────────────────────────────────────────────────────────────
@app.websocket("/ws/chat")
async def ws_chat(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            data = await websocket.receive_json()
            msg_type   = data.get("type", "message")
            msg        = data.get("message", "")
            session_id = data.get("session_id", str(uuid.uuid4()))

            if msg_type == "system_event":
                history = session_histories.setdefault(session_id, [])
                history.append({"role": "user", "content": f"<system_notification>\\n{msg}\\n</system_notification>"})
                history.append({"role": "assistant", "content": "Acknowledged."})
                continue

            if not msg or msg.startswith("`"):
                continue  # silently ignore empty or backtick-prefixed messages
            await handle_chat(websocket, store, msg, session_id)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        print(f"WebSocket error: {e}")


# ════════════════════════════════════════════════════════════════════════════
# ENTRYPOINT
# ════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    uvicorn.run("dma_server:app", host="0.0.0.0", port=8000, reload=False, log_level="info")
