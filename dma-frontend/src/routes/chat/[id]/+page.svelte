<script lang="ts">
  import { onMount, tick, getContext } from "svelte";
  import { page } from "$app/state";
  import { api } from "$lib/api";
  import {
    Send, Loader, Bot, User, Brain, Paperclip, X,
    Layers, Menu, FileText, Pencil, Trash2, Check, GitBranch,
    Search, Database, Eye, Upload, Square,
  } from "@lucide/svelte";
  import { marked } from "marked";
  import katex from "katex";

  const app: any = getContext("app");

  // ── Markdown + Math renderer ─────────────────────────────
  function renderMarkdown(text: string): string {
    if (!text) return "";
    // First, protect LaTeX blocks from markdown parsing
    const blocks: string[] = [];
    // Block math: $$...$$
    let processed = text.replace(/\$\$([\s\S]*?)\$\$/g, (_m, tex) => {
      const idx = blocks.length;
      try {
        blocks.push(katex.renderToString(tex.trim(), { displayMode: true, throwOnError: false }));
      } catch { blocks.push(`<pre class="math-error">${tex}</pre>`); }
      return `%%MATHBLOCK${idx}%%`;
    });
    // Inline math: $...$  (but not $$)
    processed = processed.replace(/(?<!\$)\$(?!\$)([^$\n]+?)\$/g, (_m, tex) => {
      const idx = blocks.length;
      try {
        blocks.push(katex.renderToString(tex.trim(), { displayMode: false, throwOnError: false }));
      } catch { blocks.push(`<code class="math-error">${tex}</code>`); }
      return `%%MATHBLOCK${idx}%%`;
    });
    // Parse markdown
    let html = marked.parse(processed, { async: false, breaks: true }) as string;
    // Restore math blocks
    html = html.replace(/%%MATHBLOCK(\d+)%%/g, (_m, idx) => blocks[parseInt(idx)]);
    return html;
  }

  const DMA_SERVER = "http://localhost:8000";

  // ── Per-chat state ────────────────────────────────────────
  let messages = $state<any[]>([]);
  let input = $state("");
  let streaming = $state(false);
  let chatFiles = $state<File[]>([]);
  let messagesEl = $state<HTMLElement | null>(null);
  let rightOpen = $state(false);
  let keyboardOffset = $state(0);
  let isMobile = $state(false);
  let serverOnline = $state<boolean | null>(null);
  let serverError = $state<string | null>(null);
  let serverModel = $state("");

  // ── RAG event dialog ──
  interface RagEvent {
    type: "query" | "write";
    query: string;
    result: string;
  }
  let dialogEvent = $state<RagEvent | null>(null);
  function openDialog(ev: RagEvent) { dialogEvent = ev; }
  function closeDialog() { dialogEvent = null; }

  // ── Session ID & Docs for DMA server ──
  let sessionId = $state("");
  let uploadedDocs = $state<any[]>([]);

  async function fetchDocs() {
    if (!sessionId) return;
    try {
      const res = await fetch(`${DMA_SERVER}/api/docs?session_id=${sessionId}`);
      if (res.ok) {
        const d = await res.json();
        uploadedDocs = d.docs || [];
      }
    } catch (e) {
      console.error(e);
    }
  }

  let sessionTokens = $state<number>(0);
  let maxTokens = $state<number>(4096);

  async function checkServer() {
    serverOnline = null;
    try {
      const r = await fetch(`${DMA_SERVER}/health`, { signal: AbortSignal.timeout(5000) });
      const data = await r.json();
      serverOnline = data.status === "ok";
      serverModel = data.model ?? "";
    } catch {
      serverOnline = false;
    }
  }

  let chatId = $derived(Number(page.params.id));
  let activeChat = $derived(
    (app.chats as any[]).find((c: any) => c.id === chatId),
  );

  $effect(() => {
    if (chatId) loadChat(chatId);
  });

  async function loadChat(id: number) {
    const data = await api.getChat(id);
    messages = data.chat?.messages || [];
    // Create a session ID tied to this chat
    sessionId = `chat_${id}`;
    await fetchDocs();
    await tick();
    scrollBottom();
  }

  onMount(() => {
    checkServer();
    isMobile = window.matchMedia("(pointer: coarse)").matches;
    if (!window.visualViewport) return;
    function update() {
      const vv = window.visualViewport!;
      const offset = window.innerHeight - vv.height - vv.offsetTop;
      keyboardOffset = Math.max(0, offset);
      if (offset > 0) scrollBottom();
    }
    window.visualViewport.addEventListener("resize", update);
    window.visualViewport.addEventListener("scroll", update);
    return () => {
      window.visualViewport!.removeEventListener("resize", update);
      window.visualViewport!.removeEventListener("scroll", update);
    };
  });

  // ── Parse message text into segments with clickable RAG buttons ──
  type MessageSegment =
    | { kind: "text"; text: string }
    | { kind: "rag"; tagType: "query" | "write"; label: string; eventIdx: number };

  function parseMessageSegments(text: string, ragEvents: RagEvent[], startIdx: number = 0): MessageSegment[] {
    const segs: MessageSegment[] = [];
    const TAG_RE = /<(query|write)[^>]*>([\s\S]*?)<\/(?:query|write)>/g;
    let last = 0;
    let eventIdx = startIdx;
    let m: RegExpExecArray | null;

    while ((m = TAG_RE.exec(text)) !== null) {
      if (m.index > last) {
        segs.push({ kind: "text", text: text.slice(last, m.index) });
      }
      const tagType = m[1] as "query" | "write";
      const inner   = m[2].trim();
      
      // Match with ragEvents if possible, else just use the index
      segs.push({
        kind: "rag",
        tagType,
        label: inner.slice(0, 80) + (inner.length > 80 ? "\u2026" : ""),
        eventIdx,
      });
      eventIdx++;
      last = m.index + m[0].length;
    }

    if (last < text.length) {
      // Strip <response> and other internal XML from final display
      const remaining = text.slice(last).replace(/<(?:response|think)[^>]*>[\s\S]*?<\/(?:response|think)>/g, "").replace(/<\/?(?:response|think)[^>]*>/g, "");
      if (remaining.trim() || text.slice(last).length < 10) {
          segs.push({ kind: "text", text: remaining });
      }
    }
    return segs;
  }

  // ── Streaming via WebSocket ────────────────────────────────
  let editingIdx = $state<number | null>(null);
  let editDraft  = $state("");
  let ws = $state<WebSocket | null>(null);
  let streamResolve: (() => void) | null = null;

  function stopStream() {
    if (!streaming) return;
    // Close the WS connection to abort server-side generation
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.close();
      ws = null;
    }
    // Resolve the pending stream promise so send() finishes
    if (streamResolve) {
      streamResolve();
      streamResolve = null;
    }
    streaming = false;
    // Clean up isThinking on the last message
    messages = messages.map((m, i) =>
      i === messages.length - 1 && m.role === "assistant" ? { ...m, isThinking: false } : m,
    );
  }

  function connectWs(): Promise<WebSocket> {
    return new Promise((resolve, reject) => {
      const sock = new WebSocket("ws://localhost:8000/ws/chat");
      sock.onopen  = () => resolve(sock);
      sock.onerror = () => reject(new Error("WebSocket connection failed"));
      // Set a timeout for connection
      setTimeout(() => reject(new Error("WebSocket timeout")), 5000);
    });
  }

  async function streamFrom(msgs: any[], assistantIdx: number) {
    streaming = true;
    let currentRagEvent: Partial<RagEvent> | null = null;

    const lastUserContent = msgs.slice(0, assistantIdx)
      .filter((m: any) => m.role === "user")
      .pop()?.content ?? "";

    try {
      // Connect (or reuse) WebSocket
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        ws = await connectWs();
      }

      // Create a promise that resolves when the "done" event arrives
      await new Promise<void>((resolve, reject) => {
        streamResolve = resolve;
        ws!.onmessage = async (event) => {
          try {
            const ev = JSON.parse(event.data);
            const evType = ev.type;
            const evText = ev.text ?? "";

            if (evType === "done") {
              if (ev.meta) {
                sessionTokens = ev.meta.tokens;
                maxTokens = ev.meta.max_tokens;
              }
              resolve();
              return;
            }

            if (evType === "error") {
              messages = messages.map((m, i) =>
                i === assistantIdx ? { ...m, content: `_(Error: ${evText})_`, isThinking: false } : m,
              );
              resolve();
              return;
            }

            if (evType === "query" || evType === "write") {
              if (currentRagEvent && currentRagEvent.type === evType) {
                currentRagEvent.query += evText;
              } else {
                currentRagEvent = { type: evType, query: evText, result: "" };
              }
              // Do NOT return here! We need these tokens appended to msg.content
              // so parseMessageSegments can find them to render the buttons!
            }

            if (evType === "tool_result") {
              if (currentRagEvent) {
                currentRagEvent.result = (currentRagEvent.result || "") + evText;
                const completed = { ...currentRagEvent } as RagEvent;
                messages = messages.map((m, i) =>
                  i === assistantIdx
                    ? { ...m, ragEvents: [...(m.ragEvents ?? []), completed] }
                    : m,
                );
                currentRagEvent = null;
              }
              return;
            }

            // Thinking or answer tokens
            const updated = { ...messages[assistantIdx] };
            if (evType === "thinking") {
              updated.thinking = (updated.thinking || "") + evText;
              updated.isThinking = true;
            } else {
              // Both "answer" and "query"/"write" tokens are appended to content
              // so they can be parsed in-line by parseMessageSegments
              updated.content = (updated.content || "") + evText;
              if (evType === "answer") updated.isThinking = false;
            }

            messages = messages.map((m, i) => (i === assistantIdx ? updated : m));
            await tick();
            scrollBottom();
          } catch { /* skip bad JSON */ }
        };

        ws!.onerror = () => reject(new Error("WebSocket error during stream"));
        ws!.onclose = () => resolve(); // treat close as done

        // Send the message
        ws!.send(JSON.stringify({
          message: lastUserContent,
          session_id: sessionId,
        }));
      });

    } catch (e: any) {
      const isOffline = e.message?.includes("WebSocket") || e.message?.includes("connection");
      if (isOffline) {
        serverError = "DMA server is offline. Start it with: python dma_server.py";
        serverOnline = false;
      }
      messages = messages.map((m, i) =>
        i === assistantIdx
          ? { ...m, content: isOffline ? "_(DMA server offline)_" : `_(Error: ${e.message})_`, isThinking: false }
          : m,
      );
    } finally {
      streaming = false;
      await api.updateChat(chatId, messages);
      const first = messages.find((m) => m.role === "user")?.content?.slice(0, 40);
      if (first) {
        app.patchChatTitle(chatId, first);
        await api.updateChat(chatId, messages, first);
      }
    }
  }

  // ── Upload files to DMA server /ingest ────────────────────
  async function uploadFiles() {
    if (!chatFiles.length) return;
    for (const f of chatFiles) {
      try {
        const formData = new FormData();
        formData.append("file", f);
        formData.append("collection", "documents");
        formData.append("session_id", sessionId);
        const r = await fetch(`${DMA_SERVER}/ingest`, { method: "POST", body: formData });
        const data = await r.json();
        console.log(`Ingested ${f.name}:`, data);
      } catch (e) {
        console.error(`Failed to ingest ${f.name}:`, e);
      }
    }
    chatFiles = [];
    await fetchDocs();
  }

  async function send() {
    if ((!input.trim() && !chatFiles.length) || streaming) return;

    let attachedNames = "";
    if (chatFiles.length > 0) {
      attachedNames = `[Attached files: ${chatFiles.map(f => f.name).join(", ")}]\n\n`;
      await uploadFiles();
    }

    const userMsg = { role: "user", content: attachedNames + input.trim() };
    const assistantMsg = { role: "assistant", content: "", thinking: "", isThinking: false, ragEvents: [] };
    messages = [...messages, userMsg, assistantMsg];
    input = "";
    const idx = messages.length - 1;
    await tick(); scrollBottom();
    await streamFrom(messages, idx);
  }

  async function deleteMessage(i: number) {
    if (streaming) return;
    if (messages[i].role === "user") {
      messages = messages.filter((_, j) => j !== i && j !== i + 1);
    } else {
      messages = messages.filter((_, j) => j !== i);
    }
    await api.updateChat(chatId, messages);
  }

  function startEdit(i: number) {
    if (streaming) return;
    editingIdx = i;
    editDraft = messages[i].content;
  }

  function cancelEdit() {
    editingIdx = null;
    editDraft = "";
  }

  async function confirmEdit(i: number) {
    if (!editDraft.trim() || streaming) return;
    const edited = { role: "user", content: editDraft.trim(), _branched: true };
    const assistantMsg = { role: "assistant", content: "", thinking: "", isThinking: false, ragEvents: [] };
    messages = [...messages.slice(0, i), edited, assistantMsg];
    editingIdx = null;
    editDraft = "";
    const idx = messages.length - 1;
    await tick(); scrollBottom();
    await streamFrom(messages, idx);
  }

  function scrollBottom() {
    if (messagesEl) messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function handleKey(e: KeyboardEvent) {
    if (isMobile) return;
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  }

  function removeFile(i: number) {
    chatFiles = chatFiles.filter((_, j) => j !== i);
  }

  function handleDrop(e: DragEvent) {
    e.preventDefault();
    chatFiles = [...chatFiles, ...Array.from(e.dataTransfer?.files || [])];
  }
</script>

<!-- Page wrapper -->
<div class="page-wrap">

{#if serverError}
  <div class="offline-toast" role="alert">
    <span>⚠ {serverError}</span>
    <button onclick={() => { serverError = null; checkServer(); }}>Retry</button>
    <button class="dismiss" onclick={() => (serverError = null)}>✕</button>
  </div>
{/if}

<header class="topbar">
  <button
    class="hamburger"
    onclick={() => app.setDrawerOpen(true)}
    title="Menu"
  >
    <Menu size={18} />
  </button>

  <span class="chat-name">{activeChat?.title ?? "Chat"}</span>

  <div class="topbar-right">
    <span class="model-pill"><Bot size={12} /> {serverModel || "gemma-4"}</span>
    <span class="status-dot" class:online={serverOnline === true} class:offline={serverOnline === false} title={serverOnline ? "DMA server online" : "DMA server offline"}></span>
    <button
      class="icon-btn"
      onclick={() => (rightOpen = !rightOpen)}
      title="Chat info"
    >
      <Layers size={15} />
    </button>
  </div>
</header>

<div class="body">
  <div class="messages" bind:this={messagesEl}>
    {#each messages as msg, i (i)}
      <div class="msg" class:user={msg.role === "user"}>
        <div class="msg-body">

          {#if editingIdx === i}
            <div class="edit-box">
              <textarea
                rows={3}
                bind:value={editDraft}
                onkeydown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); confirmEdit(i); } if (e.key === "Escape") cancelEdit(); }}
                style="resize:vertical; width:100%; min-height:60px;"
              ></textarea>
              <div class="edit-actions">
                <span class="branch-label"><GitBranch size={11} /> Branch from here</span>
                <button class="edit-confirm" onclick={() => confirmEdit(i)} title="Confirm edit">
                  <Check size={13} /> Send
                </button>
                <button class="edit-cancel" onclick={cancelEdit} title="Cancel">Cancel</button>
              </div>
            </div>
          {:else}
            {#if msg.thinking}
              {@const thinkSegs = parseMessageSegments(msg.thinking, msg.ragEvents ?? [])}
              <details class="thinking-block" open={msg.isThinking}>
                <summary><Brain size={12} /> Thinking…</summary>
                <pre class="thinking-text">{#each thinkSegs as seg}{#if seg.kind === "text"}{seg.text}{:else}<button
                      class="rag-call {seg.tagType === 'query' ? 'rag-query' : 'rag-write'}"
                      onclick={() => { const ev = (msg.ragEvents ?? [])[seg.eventIdx]; if (ev) openDialog(ev); }}
                      title="Click to inspect {seg.tagType}"
                    ><Eye size={10} /> {seg.tagType === "query" ? "🔍" : "✍️"} {seg.label}</button>{/if}{/each}</pre>
              </details>
            {/if}

            <div class="msg-text">
              {#each parseMessageSegments(msg.content, msg.ragEvents ?? [], (parseMessageSegments(msg.thinking || "", msg.ragEvents ?? []).filter(s => s.kind === 'rag').length)) as seg}
                {#if seg.kind === "text"}
                  {#if msg.role === "assistant"}
                    <div class="rendered-md">{@html renderMarkdown(seg.text)}</div>
                  {:else}
                    {seg.text}
                  {/if}
                {:else}
                  <button
                    class="rag-call-block {seg.tagType === 'query' ? 'rag-query' : 'rag-write'}"
                    onclick={() => { 
                      const ev = (msg.ragEvents ?? [])[seg.eventIdx];
                      if (ev) openDialog(ev);
                    }}
                  >
                    <span>{seg.tagType === "query" ? "🔍" : "✍️"}</span>
                    <span class="rag-block-code">{seg.tagType}(<span style="color:var(--accent-light, #a5b4fc)">{seg.label}</span>)</span>
                  </button>
                {/if}
              {/each}
              {#if (msg.isThinking || streaming) && !msg.content && i === messages.length - 1}
                <span class="cursor">▍</span>
              {/if}
            </div>
            {#if msg.role === "assistant" && streaming && i === messages.length - 1 && msg.content}
              <span class="cursor">▍</span>
            {/if}

            {#if !streaming}
              <div class="msg-actions" class:user-actions={msg.role === "user"}>
                {#if msg.role === "user"}
                  <button class="act-btn" onclick={() => startEdit(i)} title="Edit & branch">
                    <Pencil size={12} />
                  </button>
                {/if}
                <button class="act-btn danger" onclick={() => deleteMessage(i)} title="Delete">
                  <Trash2 size={12} />
                </button>
              </div>
            {/if}
          {/if}

        </div>
      </div>
    {/each}

    {#if dialogEvent}
      <div
        class="rag-dialog-backdrop"
        role="button"
        tabindex="-1"
        onclick={closeDialog}
        onkeydown={(e) => e.key === "Escape" && closeDialog()}
      >
        <div class="rag-dialog" onclick={(e) => e.stopPropagation()}>
          <div class="rag-dialog-header">
            <span class="rag-dialog-type">{dialogEvent.type === "query" ? "🔍 Document Search" : "✍️ Memory Write"}</span>
            <button class="rag-dialog-close" onclick={closeDialog}>✕</button>
          </div>
          <div class="rag-dialog-section">
            <div class="rag-dialog-label">{dialogEvent.type === "query" ? "Query" : "Content"}</div>
            <pre class="rag-dialog-pre">{dialogEvent.query.replace(/<\/?(?:query|write)[^>]*>/g, '').trim()}</pre>
          </div>
          <div class="rag-dialog-section">
            <div class="rag-dialog-label">Result</div>
            <pre class="rag-dialog-pre result">{dialogEvent.result || "No results"}</pre>
          </div>
        </div>
      </div>
    {/if}

    <div class="spacer"></div>
  </div>

  <!-- Floating input -->
  <div class="input-float" style="bottom: calc(20px + {keyboardOffset}px)">
    {#if chatFiles.length}
      <div class="file-chips">
        {#each chatFiles as f, i}
          <span class="chip"
            >{f.name}
            <button onclick={() => removeFile(i)}><X size={10} /></button></span
          >
        {/each}
      </div>
    {/if}
    <div
      class="input-row"
      ondragover={(e) => e.preventDefault()}
      ondrop={handleDrop}
      role="region"
      aria-label="Message input"
    >
      <label class="attach-btn" title="Upload document (PDF, TXT, MD)">
        <Paperclip size={20} />
        <input
          type="file"
          multiple
          accept=".pdf,.txt,.md,.csv,.jsonl"
          style="display:none"
          onchange={(e) => {
            chatFiles = [
              ...chatFiles,
              ...Array.from((e.target as HTMLInputElement).files || []),
            ];
          }}
        />
      </label>
      <textarea
        rows={1}
        placeholder="Message… (Shift+Enter for newline)"
        bind:value={input}
        onkeydown={handleKey}
        style="resize:none; field-sizing:content; min-height:28px; max-height:300px;"
      ></textarea>
      {#if streaming}
        <button
          class="send-btn stop-btn"
          onclick={stopStream}
          title="Stop generation"
        >
          <Square size={15} />
        </button>
      {:else}
        <button
          class="send-btn"
          onclick={send}
          disabled={!input.trim() && !chatFiles.length}
        >
          <Send size={15} />
        </button>
      {/if}
    </div>
  </div>

  <!-- Right drawer -->
  {#if rightOpen}
    <div class="right-backdrop" onclick={() => (rightOpen = false)} role="presentation"></div>
    <aside class="right-panel">
      <div class="rp-top">
        <span>Context</span>
        <button class="icon-btn" onclick={() => (rightOpen = false)}><X size={14} /></button>
      </div>

      <div class="rp-section">
        <h3><FileText size={13} /> Documents</h3>
        {#if chatFiles.length === 0}
          <label class="upload-hint">
            <Paperclip size={13} /> Attach files to upload
            <input type="file" multiple accept=".pdf,.txt,.md,.csv,.jsonl" style="display:none"
              onchange={(e) => { chatFiles = [...chatFiles, ...Array.from((e.target as HTMLInputElement).files || [])]; }}
            />
          </label>
        {:else}
          <ul class="rp-files">
            {#each chatFiles as f, i}
              <li>
                <FileText size={12} /><span>{f.name}</span>
                <button onclick={() => removeFile(i)}><X size={11} /></button>
              </li>
            {/each}
          </ul>
        {/if}

        {#if uploadedDocs.length > 0}
          <div class="rp-divider" style="margin: 12px 0;"></div>
          <h4 style="font-size: 0.75rem; color: var(--muted); margin-bottom: 8px; text-transform: uppercase;">Knowledge Base</h4>
          <ul class="rp-files">
            {#each uploadedDocs as doc}
              <li>
                <Database size={12} class="doc-icon-ready" style="color: var(--accent)" />
                <span>{doc.name}</span>
                <span style="margin-left: auto; font-size: 0.7rem; color: var(--muted)">{doc.chunks} chunks</span>
              </li>
            {/each}
          </ul>
        {/if}
      </div>

      <div class="rp-divider"></div>

      <div class="rp-section">
        <h3><Bot size={13} /> Model</h3>
        <div class="rp-model-info">
          <span class="model-name-text">{serverModel || "Gemma 4 E2B"}</span>
          <span class="model-sub-text">Local GGUF via llama.cpp</span>
        </div>
        <div class="rp-server-status">
          <span class="status-dot" class:online={serverOnline === true} class:offline={serverOnline === false}></span>
          <span>{serverOnline ? "DMA Server Online" : serverOnline === null ? "Checking…" : "DMA Server Offline"}</span>
          {#if serverOnline === false}
            <button class="retry-btn" onclick={checkServer}>Retry</button>
          {/if}
        </div>
      </div>

      <div class="rp-divider"></div>

      <div class="rp-section">
        <h3><Brain size={13} /> Session stats</h3>
        <div class="rp-stats">
          <span class="rp-stat"><span class="rp-val">{messages.filter((m) => m.thinking).length}</span> thinking</span>
          <span class="rp-stat"><span class="rp-val">{messages.reduce((acc, m) => acc + (m.ragEvents?.length ?? 0), 0)}</span> tool calls</span>
          <span class="rp-stat"><span class="rp-val">{messages.length}</span> messages</span>
          <span class="rp-stat"><span class="rp-val">{sessionTokens}/{maxTokens}</span> tokens window</span>
        </div>
        <a href="/docs" class="upload-hint"><FileText size={12} /> Knowledge base</a>
      </div>
    </aside>
  {/if}
</div>
</div>

<style>
  .topbar {
    display: flex; align-items: center; gap: 10px;
    padding: 12px 20px; border-bottom: 1px solid var(--border);
    font-size: 0.9rem; font-weight: 500; flex-shrink: 0;
  }
  .chat-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .topbar-right { display: flex; align-items: center; gap: 8px; }

  .hamburger {
    display: none; color: var(--muted); padding: 5px;
    border-radius: 7px; transition: background 0.12s, color 0.12s; flex-shrink: 0;
  }
  .hamburger:hover { background: var(--surface-2); color: var(--text); }

  .model-pill {
    display: flex; align-items: center; gap: 5px; padding: 3px 10px;
    background: var(--surface-2); border: 1px solid var(--border);
    border-radius: 99px; font-size: 0.78rem; color: var(--muted);
  }

  .status-dot {
    width: 8px; height: 8px; border-radius: 50%;
    background: var(--muted); flex-shrink: 0;
  }
  .status-dot.online { background: #22c55e; box-shadow: 0 0 6px #22c55e88; }
  .status-dot.offline { background: var(--danger); box-shadow: 0 0 6px rgba(239,68,68,0.4); }

  .icon-btn {
    padding: 6px; border-radius: 7px; color: var(--muted);
    transition: background 0.12s, color 0.12s;
  }
  .icon-btn:hover { background: var(--surface-2); color: var(--text); }

  .body { flex: 1; display: flex; overflow: hidden; position: relative; }

  .messages {
    flex: 1; overflow-y: auto; padding: 28px 32px;
    display: flex; flex-direction: column; gap: 22px;
  }

  .spacer { height: 200px; flex-shrink: 0; }

  .msg { display: flex; gap: 12px; animation: slide-in 0.15s ease; }
  .msg.user { justify-content: flex-end; }
  .msg-body { max-width: 68%; display: flex; flex-direction: column; gap: 8px; position: relative; }
  .msg.user .msg-body { align-items: flex-end; }

  .msg-actions { display: flex; gap: 3px; opacity: 0; transition: opacity 0.15s; margin-top: 2px; }
  .msg-body:hover .msg-actions { opacity: 1; }
  .user-actions { justify-content: flex-end; }

  .act-btn {
    display: flex; align-items: center; padding: 4px 6px; border-radius: 6px;
    color: var(--muted); background: var(--surface-2); border: 1px solid var(--border);
    transition: background 0.12s, color 0.12s; font-size: 0.75rem;
  }
  .act-btn:hover { background: var(--border); color: var(--text); }
  .act-btn.danger:hover { color: var(--danger, #e05555); }

  .edit-box { display: flex; flex-direction: column; gap: 8px; width: 100%; min-width: 280px; }
  .edit-box textarea {
    background: var(--surface-2); border: 1px solid var(--accent); border-radius: 8px;
    padding: 8px 12px; font-size: 0.93rem; line-height: 1.6; color: var(--text); font-family: inherit;
  }
  .edit-actions { display: flex; align-items: center; gap: 8px; }
  .branch-label { display: flex; align-items: center; gap: 4px; font-size: 0.74rem; color: var(--muted); flex: 1; }
  .edit-confirm {
    display: flex; align-items: center; gap: 5px; padding: 5px 14px;
    background: var(--accent); color: #fff; border-radius: 7px; font-size: 0.82rem; transition: background 0.15s;
  }
  .edit-confirm:hover { background: var(--accent-hover, var(--accent)); filter: brightness(1.1); }
  .edit-cancel {
    padding: 5px 12px; background: var(--surface-2); color: var(--muted);
    border-radius: 7px; font-size: 0.82rem; border: 1px solid var(--border); transition: background 0.12s;
  }
  .edit-cancel:hover { background: var(--border); color: var(--text); }

  .thinking-block {
    background: var(--surface-2); border: 1px solid var(--border);
    border-left: 2px solid var(--thinking); border-radius: 6px;
    font-size: 0.78rem; color: var(--muted); overflow: hidden;
  }
  .thinking-block summary {
    display: flex; align-items: center; gap: 5px; padding: 6px 10px;
    cursor: pointer; color: var(--thinking); list-style: none;
  }
  .thinking-text {
    padding: 6px 10px 10px; white-space: pre-wrap; font-family: monospace;
    font-size: 0.75rem; max-height: 200px; overflow-y: auto;
  }

  .rag-call-block {
    display: block; width: 100%; text-align: left;
    background: rgba(30, 58, 138, 0.4);
    color: #93c5fd;
    padding: 8px 12px;
    border-radius: 6px;
    margin: 8px 0;
    font-size: 0.8rem;
    font-family: monospace;
    border: 1px solid rgba(29, 78, 216, 0.5);
    cursor: pointer;
    transition: background 0.15s;
  }
  .rag-call-block:hover {
    background: rgba(30, 64, 175, 0.6);
  }
  .rag-call-block.rag-write {
    background: rgba(17, 24, 39, 0.5);
    color: #d1d5db;
    border-color: rgba(75, 85, 99, 0.5);
  }
  .rag-call-block.rag-write:hover {
    background: rgba(31, 41, 55, 0.8);
  }
  .rag-block-code { margin-left: 6px; }

  .rag-call {
    display: inline-flex; align-items: center; gap: 4px;
    font-family: monospace; font-size: 0.72rem; padding: 2px 8px;
    border-radius: 4px; cursor: pointer; transition: background 0.12s, transform 0.1s;
    border: 1px solid transparent; margin: 2px 0;
  }
  .rag-query { color: #7eb8f7; background: rgba(126,184,247,0.08); border-color: rgba(126,184,247,0.2); }
  .rag-write { color: #82e0aa; background: rgba(130,224,170,0.08); border-color: rgba(130,224,170,0.2); }
  .rag-query:hover { background: rgba(126,184,247,0.18); transform: translateY(-1px); }
  .rag-write:hover { background: rgba(130,224,170,0.18); transform: translateY(-1px); }

  .rag-dialog-backdrop {
    position: fixed; inset: 0; background: rgba(0,0,0,0.55);
    display: flex; align-items: center; justify-content: center;
    z-index: 200; animation: fade-in 0.15s ease; cursor: default;
  }
  .rag-dialog {
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    width: min(580px, calc(100vw - 32px)); max-height: 80vh; overflow-y: auto;
    display: flex; flex-direction: column; animation: slide-up 0.18s ease;
    position: relative; z-index: 201; cursor: auto;
  }
  .rag-dialog-header { display: flex; align-items: center; gap: 10px; padding: 12px 16px; border-bottom: 1px solid var(--border); }
  .rag-dialog-type { font-size: 0.88rem; font-weight: 600; flex: 1; }
  .rag-dialog-close { color: var(--muted); font-size: 0.9rem; padding: 3px 7px; border-radius: 6px; transition: background 0.1s; }
  .rag-dialog-close:hover { background: var(--border); color: var(--text); }
  .rag-dialog-section { padding: 12px 16px; display: flex; flex-direction: column; gap: 6px; }
  .rag-dialog-section + .rag-dialog-section { border-top: 1px solid var(--border); }
  .rag-dialog-label { font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); }
  .rag-dialog-pre {
    background: var(--surface-2); border: 1px solid var(--border); border-radius: 7px;
    padding: 10px 12px; font-family: monospace; font-size: 0.78rem;
    white-space: pre-wrap; word-break: break-word; max-height: 240px;
    overflow-y: auto; line-height: 1.6; color: var(--text);
  }
  .rag-dialog-pre.result { border-left: 2px solid var(--accent); }

  @keyframes slide-up { from { opacity: 0; transform: translateY(12px); } to { opacity: 1; transform: none; } }

  .msg-text { white-space: pre-wrap; line-height: 1.7; font-size: 0.95rem; }
  .msg.user .msg-text {
    background: var(--surface-2); color: var(--text);
    padding: 10px 16px; border-radius: 10px; border: 1px solid var(--border);
  }

  .cursor { color: var(--accent); animation: blink 0.8s step-end infinite; }

  .input-float {
    position: absolute; bottom: 20px; left: 50%; transform: translateX(-50%);
    width: min(760px, calc(100% - 48px)); display: flex; flex-direction: column; gap: 8px;
    z-index: 5; background: color-mix(in srgb, var(--bg) 85%, transparent);
    backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
    border: 1px solid var(--border); border-radius: 14px; padding: 10px 14px;
    box-shadow: 0 8px 32px rgba(0, 0, 0, 0.25);
  }

  .file-chips { display: flex; flex-wrap: wrap; gap: 5px; }
  .chip {
    display: flex; align-items: center; gap: 4px; padding: 2px 8px;
    background: var(--surface-2); border: 1px solid var(--border);
    border-radius: 99px; font-size: 0.75rem; color: var(--muted);
  }
  .chip button:hover { color: var(--danger); }

  .input-row { display: flex; align-items: center; gap: 10px; }
  .input-row textarea { flex: 1; background: transparent; border: none; border-radius: 0; padding: 4px 0; line-height: 1.6; font-size: 0.95rem; }
  .input-row textarea:focus { border: none; box-shadow: none; }

  .attach-btn { display: flex; align-items: center; color: var(--muted); cursor: pointer; padding: 3px; transition: color 0.12s; flex-shrink: 0; }
  .attach-btn:hover { color: var(--text); }

  .send-btn {
    background: var(--accent); color: #fff; border-radius: 8px; padding: 8px 12px;
    display: flex; align-items: center; flex-shrink: 0; transition: background 0.15s, opacity 0.15s;
  }
  .send-btn:hover:not(:disabled) { background: var(--accent-hover); }
  .send-btn:disabled { opacity: 0.4; cursor: default; }
  .send-btn.stop-btn {
    background: #dc2626; cursor: pointer;
  }
  .send-btn.stop-btn:hover { background: #b91c1c; }

  /* ── Rendered Markdown ── */
  .rendered-md { display: inline; white-space: normal; }
  .rendered-md :global(p) { margin: 0; }
  .rendered-md :global(p + p) { margin-top: 0.4em; }
  .rendered-md :global(h1),
  .rendered-md :global(h2),
  .rendered-md :global(h3) {
    margin: 0.8em 0 0.3em; font-weight: 600; color: var(--text);
  }
  .rendered-md :global(h1) { font-size: 1.3em; }
  .rendered-md :global(h2) { font-size: 1.15em; }
  .rendered-md :global(h3) { font-size: 1.05em; }
  .rendered-md :global(ul),
  .rendered-md :global(ol) { padding-left: 1.5em; margin: 0.3em 0; }
  .rendered-md :global(li) { margin: 0.15em 0; }
  .rendered-md :global(blockquote) {
    border-left: 3px solid var(--accent); padding: 4px 12px;
    margin: 0.5em 0; color: var(--muted); font-style: italic;
  }
  .rendered-md :global(code) {
    background: rgba(255,255,255,0.06); padding: 1px 5px;
    border-radius: 4px; font-family: monospace; font-size: 0.88em;
  }
  .rendered-md :global(pre) {
    background: rgba(0,0,0,0.3); border: 1px solid var(--border);
    border-radius: 8px; padding: 12px 14px; overflow-x: auto;
    margin: 0.5em 0; font-size: 0.84rem; line-height: 1.5;
  }
  .rendered-md :global(pre code) {
    background: transparent; padding: 0; border-radius: 0;
  }
  .rendered-md :global(table) {
    border-collapse: collapse; margin: 0.5em 0; width: 100%;
  }
  .rendered-md :global(th),
  .rendered-md :global(td) {
    border: 1px solid var(--border); padding: 6px 10px; text-align: left;
  }
  .rendered-md :global(th) {
    background: var(--surface-2); font-weight: 600;
  }
  .rendered-md :global(a) { color: var(--accent); text-decoration: underline; }
  .rendered-md :global(strong) { color: var(--text); font-weight: 600; }
  .rendered-md :global(hr) { border: none; border-top: 1px solid var(--border); margin: 0.8em 0; }
  .rendered-md :global(.katex-display) { margin: 0.5em 0; overflow-x: auto; }

  .right-backdrop { position: absolute; inset: 0; background: rgba(0,0,0,0.25); z-index: 29; animation: fade-in 0.15s ease; }
  .right-panel {
    position: absolute; right: 0; top: 0; bottom: 0; width: 280px;
    background: var(--surface); border-left: 1px solid var(--border);
    overflow-y: auto; display: flex; flex-direction: column;
    z-index: 30; animation: slide-right 0.18s ease; box-shadow: -4px 0 20px rgba(0,0,0,0.2);
  }
  .rp-top { display: flex; align-items: center; justify-content: space-between; padding: 14px 16px; border-bottom: 1px solid var(--border); font-size: 0.85rem; font-weight: 600; }
  .rp-section { padding: 16px; display: flex; flex-direction: column; gap: 10px; }
  .rp-section h3 { display: flex; align-items: center; gap: 5px; font-size: 0.75rem; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
  .rp-divider { height: 1px; background: var(--border); }
  .rp-files { list-style: none; display: flex; flex-direction: column; gap: 4px; }
  .rp-files li { display: flex; align-items: center; gap: 6px; font-size: 0.78rem; color: var(--muted); padding: 2px 0; }
  .rp-files li span { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .rp-files button:hover { color: var(--danger); }
  .upload-hint { display: flex; align-items: center; gap: 5px; font-size: 0.8rem; color: var(--accent); cursor: pointer; transition: opacity 0.12s; text-decoration: none; }
  .upload-hint:hover { opacity: 0.75; }

  .rp-model-info { display: flex; flex-direction: column; gap: 2px; }
  .model-name-text { font-size: 0.85rem; font-weight: 500; }
  .model-sub-text { font-size: 0.72rem; color: var(--muted); }
  .rp-server-status { display: flex; align-items: center; gap: 8px; font-size: 0.78rem; color: var(--muted); margin-top: 4px; }
  .rp-stats { display: flex; flex-direction: column; gap: 5px; }
  .rp-stat { display: flex; align-items: baseline; gap: 5px; font-size: 0.78rem; color: var(--muted); }
  .rp-val { font-size: 1.1rem; font-weight: 600; color: var(--text); }
  .retry-btn { padding: 4px 12px; background: var(--surface-2); border-radius: 6px; font-size: 0.78rem; color: var(--accent); transition: background 0.12s; }
  .retry-btn:hover { background: var(--border); }

  :global(.spin) { animation: spin 0.8s linear infinite; }

  @keyframes slide-in { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
  @keyframes slide-right { from { opacity: 0; transform: translateX(12px); } to { opacity: 1; transform: none; } }
  @keyframes blink { 50% { opacity: 0; } }
  @keyframes spin { to { transform: rotate(360deg); } }
  @keyframes fade-in { from { opacity: 0; } to { opacity: 1; } }

  @media (max-width: 640px) {
    .hamburger { display: flex; }
    .msg-body { max-width: 90%; }
    .messages { padding: 16px 14px; gap: 18px; }
    .input-float { position: fixed; left: 12px; right: 12px; width: auto; transform: none; }
    .right-backdrop { position: fixed; }
    .right-panel { position: fixed; top: 0; bottom: 0; width: min(300px, 100vw); }
  }

  .page-wrap { display: flex; flex-direction: column; height: 100%; overflow: hidden; }

  .offline-toast {
    display: flex; align-items: center; gap: 10px; padding: 9px 18px;
    background: color-mix(in srgb, var(--danger, #e05555) 15%, var(--surface));
    border-bottom: 1px solid color-mix(in srgb, var(--danger, #e05555) 40%, transparent);
    font-size: 0.83rem; color: var(--text); animation: slide-down 0.2s ease; flex-shrink: 0;
  }
  .offline-toast span { flex: 1; }
  .offline-toast button { padding: 3px 10px; border-radius: 6px; background: var(--surface-2); color: var(--text); font-size: 0.78rem; transition: background 0.12s; }
  .offline-toast button:hover { background: var(--border); }
  .offline-toast .dismiss { background: transparent; padding: 3px 6px; color: var(--muted); }
  @keyframes slide-down { from { opacity: 0; transform: translateY(-8px); } to { opacity: 1; transform: none; } }
</style>
