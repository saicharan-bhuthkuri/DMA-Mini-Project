<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { api } from '$lib/api';
  import {
    ArrowLeft, Upload, FileText, Trash2, Search, X,
    FolderOpen, Bot, Loader, Send, ChevronDown
  } from '@lucide/svelte';

  const DMA_SERVER = "http://localhost:8000";

  // ── Auth ─────────────────────────────────────────────────
  let user = $state<{ id: number; username: string } | null>(null);

  onMount(async () => {
    const data = await api.me();
    if (!data.user) { goto('/'); return; }
    user = data.user;
    
    // Fetch global documents
    try {
      const res = await fetch(`${DMA_SERVER}/api/docs?session_id=global`);
      if (res.ok) {
        const d = await res.json();
        docs = d.docs || [];
      }
    } catch (e) {
      console.error("Failed to fetch docs:", e);
    }
  });

  // ── Documents ────────────────────────────────────────────
  type Doc = { id: string; name: string; size: number; chunks: number; uploadedAt: string; status: 'ready' | 'processing' | 'error' };
  let docs = $state<Doc[]>([]);
  let dragging = $state(false);
  let uploading = $state(false);
  let search = $state('');

  let filtered = $derived(
    docs.filter(d => d.name.toLowerCase().includes(search.toLowerCase()))
  );

  function fmtSize(b: number) {
    if (b > 1048576) return (b / 1048576).toFixed(1) + ' MB';
    return (b / 1024).toFixed(0) + ' KB';
  }

  function handleDrop(e: DragEvent) {
    e.preventDefault();
    dragging = false;
    const files = Array.from(e.dataTransfer?.files || []);
    uploadFiles(files);
  }

  function handleFileInput(e: Event) {
    const files = Array.from((e.target as HTMLInputElement).files || []);
    uploadFiles(files);
  }

  async function uploadFiles(files: File[]) {
    if (!files.length) return;
    uploading = true;

    for (const f of files) {
      const docId = Date.now() + Math.random().toString(36).slice(2);
      const placeholder: Doc = {
        id: docId, name: f.name, size: f.size, chunks: 0,
        uploadedAt: new Date().toISOString().slice(0, 10), status: 'processing',
      };
      docs = [...docs, placeholder];

      try {
        const formData = new FormData();
        formData.append("file", f);
        formData.append("collection", "documents");

        const r = await fetch(`${DMA_SERVER}/ingest`, { method: "POST", body: formData });
        const data = await r.json();

        docs = docs.map(d =>
          d.id === docId
            ? { ...d, status: 'ready' as const, chunks: data.chunks ?? 0 }
            : d
        );
      } catch (e: any) {
        docs = docs.map(d =>
          d.id === docId ? { ...d, status: 'error' as const } : d
        );
        console.error(`Failed to upload ${f.name}:`, e);
      }
    }

    uploading = false;
  }

  function removeDoc(id: string) {
    docs = docs.filter(d => d.id !== id);
  }

  // ── Query panel ───────────────────────────────────────────
  let queryInput = $state('');
  let queryResult = $state('');
  let querying = $state(false);

  async function runQuery() {
    if (!queryInput.trim() || querying) return;
    querying = true;
    queryResult = '';

    try {
      const r = await fetch(`${DMA_SERVER}/query/docs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: queryInput, top_k: 5 }),
      });
      const data = await r.json();
      queryResult = data.results ?? "No results.";
    } catch (e: any) {
      queryResult = `Error: ${e.message ?? "Could not reach DMA server"}`;
    }

    querying = false;
  }
</script>

<div class="page">
  <header class="topbar">
    <a href="/chat" class="back-btn"><ArrowLeft size={16} /> Back to chat</a>
    <h1>Documents</h1>
    <span class="user-badge">{user?.username ?? ''}</span>
  </header>

  <div class="content">
    <!-- Upload zone -->
    <section class="section">
      <h2>Global knowledge base</h2>
      <p class="desc">Files here are available to all chats.</p>

      <div
        class="drop-zone"
        class:dragging
        ondragover={(e) => { e.preventDefault(); dragging = true; }}
        ondragleave={() => dragging = false}
        ondrop={handleDrop}
        role="region"
        aria-label="File drop zone"
      >
        {#if uploading}
          <Loader size={22} class="spin" />
          <span>Uploading…</span>
        {:else}
          <Upload size={22} />
          <span>Drop files here or <label class="link">browse<input type="file" multiple style="display:none" onchange={handleFileInput} /></label></span>
          <small>PDF, DOCX, TXT, JSONL…</small>
        {/if}
      </div>
    </section>

    <!-- Doc list -->
    <section class="section">
      <div class="list-header">
        <h2>Files ({docs.length})</h2>
        <div class="search-row">
          <Search size={13} />
          <input type="search" placeholder="Search files…" bind:value={search} />
          {#if search}<button onclick={() => search = ''}><X size={12} /></button>{/if}
        </div>
      </div>

      {#if filtered.length === 0}
        <div class="empty">
          <FolderOpen size={30} style="color: var(--muted)" />
          <p>No files yet</p>
        </div>
      {/if}

      <ul class="doc-list">
        {#each filtered as doc (doc.id)}
          <li class="doc-item">
            <FileText size={16} style="color: var(--accent); flex-shrink:0" />
            <div class="doc-info">
              <span class="doc-name">{doc.name}</span>
              <span class="doc-meta">{fmtSize(doc.size)} · {doc.uploadedAt}</span>
            </div>
            <span class="doc-status" class:ready={doc.status === 'ready'}>
              {doc.status}
            </span>
            <button class="del-btn" onclick={() => removeDoc(doc.id)} title="Remove">
              <Trash2 size={13} />
            </button>
          </li>
        {/each}
      </ul>
    </section>

    <!-- Query panel -->
    <section class="section">
      <h2>Test RAG query</h2>
      <p class="desc">Run a direct semantic search against the knowledge base.</p>

      <div class="query-row">
        <input type="text" placeholder="Ask something…" bind:value={queryInput}
          onkeydown={(e) => { if (e.key === 'Enter') runQuery(); }}
        />
        <button class="send-btn" onclick={runQuery} disabled={querying || !queryInput.trim()}>
          {#if querying}<Loader size={14} class="spin" />{:else}<Send size={14} />{/if}
        </button>
      </div>

      {#if queryResult}
        <div class="query-result">
          <Bot size={13} style="color: var(--accent); flex-shrink:0; margin-top:2px" />
          <p>{queryResult}{#if querying}<span class="cursor">▍</span>{/if}</p>
        </div>
      {/if}
    </section>
  </div>
</div>

<style>
  .page { min-height: 100vh; display: flex; flex-direction: column; }

  .topbar {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 12px 20px;
    border-bottom: 1px solid var(--border);
    background: var(--surface);
  }
  .back-btn {
    display: flex;
    align-items: center;
    gap: 5px;
    color: var(--muted);
    font-size: 0.82rem;
    transition: color 0.12s;
  }
  .back-btn:hover { color: var(--text); }
  h1 { flex: 1; font-size: 0.95rem; font-weight: 600; }
  .user-badge { font-size: 0.78rem; color: var(--muted); }

  .content {
    max-width: 680px;
    width: 100%;
    margin: 0 auto;
    padding: 24px 16px;
    display: flex;
    flex-direction: column;
    gap: 28px;
  }

  .section { display: flex; flex-direction: column; gap: 10px; }
  h2 { font-size: 0.9rem; font-weight: 600; }
  .desc { font-size: 0.8rem; color: var(--muted); margin-top: -6px; }

  .drop-zone {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 6px;
    padding: 28px;
    border: 1.5px dashed var(--border);
    border-radius: 10px;
    color: var(--muted);
    font-size: 0.83rem;
    transition: border-color 0.15s, background 0.15s;
    cursor: pointer;
  }
  .drop-zone.dragging { border-color: var(--accent); background: rgba(99,102,241,0.05); }
  .drop-zone:hover { border-color: var(--accent); }
  .link { color: var(--accent); cursor: pointer; text-decoration: underline; }
  .drop-zone small { font-size: 0.75rem; }

  :global(.spin) { animation: spin 0.8s linear infinite; }

  .list-header { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .list-header h2 { flex: 1; }
  .search-row {
    display: flex;
    align-items: center;
    gap: 6px;
    background: var(--surface-2);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 4px 10px;
    color: var(--muted);
  }
  .search-row input {
    background: transparent;
    border: none;
    padding: 0;
    width: 150px;
    font-size: 0.82rem;
    color: var(--text);
  }
  .search-row input:focus { border: none; }
  .search-row button { color: var(--muted); }

  .empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
    padding: 24px;
    color: var(--muted);
    font-size: 0.83rem;
  }

  .doc-list { list-style: none; display: flex; flex-direction: column; gap: 4px; }
  .doc-item {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 9px 12px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    transition: border-color 0.12s;
    animation: slide-in 0.15s ease;
  }
  .doc-item:hover { border-color: var(--accent); }

  .doc-info { flex: 1; display: flex; flex-direction: column; gap: 1px; min-width: 0; }
  .doc-name { font-size: 0.83rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .doc-meta { font-size: 0.75rem; color: var(--muted); }

  .doc-status {
    font-size: 0.7rem;
    padding: 2px 7px;
    border-radius: 99px;
    background: var(--surface-2);
    color: var(--muted);
  }
  .doc-status.ready { background: rgba(99,102,241,0.12); color: var(--accent); }

  .del-btn { color: var(--muted); transition: color 0.12s; }
  .del-btn:hover { color: var(--danger); }

  .query-row { display: flex; gap: 8px; }
  .query-row input { flex: 1; }
  .send-btn {
    background: var(--accent);
    color: #fff;
    border-radius: 8px;
    padding: 6px 12px;
    display: flex;
    align-items: center;
    transition: background 0.15s, opacity 0.15s;
    flex-shrink: 0;
  }
  .send-btn:hover:not(:disabled) { background: var(--accent-hover); }
  .send-btn:disabled { opacity: 0.4; cursor: default; }

  .query-result {
    display: flex;
    gap: 10px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-left: 2px solid var(--accent);
    border-radius: 8px;
    padding: 12px;
    font-size: 0.85rem;
    line-height: 1.6;
    animation: slide-in 0.15s ease;
  }

  .cursor { color: var(--accent); animation: blink 0.8s step-end infinite; }

  @keyframes slide-in { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }
  @keyframes blink { 50% { opacity: 0; } }
  @keyframes spin { to { transform: rotate(360deg); } }
</style>
