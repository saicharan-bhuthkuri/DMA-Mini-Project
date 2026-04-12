<script lang="ts">
  import { onMount, setContext } from 'svelte';
  import { goto } from '$app/navigation';
  import { api } from '$lib/api';
  import {
    MessageSquare, Plus, Trash2, LogOut, FileText,
    ChevronLeft, ChevronRight, Moon, Sun, Menu,
  } from '@lucide/svelte';

  let { children } = $props();

  // ── Shared state ─────────────────────────────────────────
  let user     = $state<{ id: number; username: string } | null>(null);
  let chats    = $state<any[]>([]);
  let sidebarOpen = $state(true);
  let drawerOpen  = $state(false);
  let theme    = $state('dark');

  // ── Context for child pages ───────────────────────────────
  setContext('app', {
    get chats()      { return chats; },
    get user()       { return user; },
    get theme()      { return theme; },
    get drawerOpen() { return drawerOpen; },
    setDrawerOpen(v: boolean) { drawerOpen = v; },

    async newChat() {
      const data = await api.createChat('New chat', []);
      if (data.chat) {
        chats = [data.chat, ...chats];
        drawerOpen = false;
        goto('/chat/' + data.chat.id);
      }
    },
    openChat(id: number) {
      drawerOpen = false;
      goto('/chat/' + id);
    },
    async deleteChat(e: MouseEvent, id: number) {
      e.stopPropagation();
      await api.deleteChat(id);
      chats = chats.filter((c: any) => c.id !== id);
    },
    patchChatTitle(id: number, title: string) {
      chats = chats.map((c: any) => c.id === id ? { ...c, title } : c);
    },
  });

  // ── Auth + init ───────────────────────────────────────────
  onMount(async () => {
    const data = await api.me();
    if (!data.user) { goto('/'); return; }
    user = data.user;
    const chatData = await api.getChats();
    chats = chatData.chats || [];
    setTheme(localStorage.getItem('theme') || 'dark');
  });

  function setTheme(t: string) {
    theme = t;
    localStorage.setItem('theme', t);
    document.documentElement.classList.toggle('light', t === 'light');
  }

  async function logout() {
    await api.logout();
    goto('/');
  }
</script>

<div class="layout">
  <!-- Backdrop (mobile drawer) -->
  {#if drawerOpen}
    <div class="backdrop" onclick={() => drawerOpen = false} role="presentation"></div>
  {/if}

  <!-- Sidebar -->
  <aside class="sidebar" class:closed={!sidebarOpen} class:drawer-open={drawerOpen}>
    <div class="sb-header">
      {#if sidebarOpen || drawerOpen}
        <span class="brand">RAG Studio</span>
      {/if}
      <button class="icon-btn" onclick={() => { sidebarOpen = !sidebarOpen; drawerOpen = false; }} title="Toggle sidebar">
        {#if sidebarOpen || drawerOpen}<ChevronLeft size={16} />{:else}<ChevronRight size={16} />{/if}
      </button>
    </div>

    {#if sidebarOpen || drawerOpen}
      <button class="new-btn" onclick={async () => {
        const ctx: any = { newChat: () => {} };
        const data = await api.createChat('New chat', []);
        if (data.chat) { chats = [data.chat, ...chats]; drawerOpen = false; goto('/chat/' + data.chat.id); }
      }}>
        <Plus size={15} /> New chat
      </button>

      <nav class="chat-list">
        {#each chats as chat (chat.id)}
          <a
            href="/chat/{chat.id}"
            class="chat-item"
            onclick={() => drawerOpen = false}
          >
            <MessageSquare size={14} />
            <span class="chat-title">{chat.title}</span>
            <button class="del-btn" onclick={async (e) => {
              e.preventDefault(); e.stopPropagation();
              await api.deleteChat(chat.id);
              chats = chats.filter((c: any) => c.id !== chat.id);
            }} title="Delete">
              <Trash2 size={12} />
            </button>
          </a>
        {/each}
      </nav>

      <div class="sb-footer">
        <a href="/docs" class="icon-btn row-btn"><FileText size={14} /> Documents</a>
        <button class="icon-btn" onclick={() => setTheme(theme === 'dark' ? 'light' : 'dark')} title="Theme">
          {#if theme === 'dark'}<Sun size={15} />{:else}<Moon size={15} />{/if}
        </button>
        <button class="icon-btn" onclick={logout} title="Logout"><LogOut size={15} /></button>
      </div>
    {/if}
  </aside>

  <!-- Page content -->
  <main class="main">
    {@render children()}
  </main>
</div>

<style>
  .layout {
    display: flex;
    height: 100dvh;
    overflow: hidden;
  }

  /* ── Sidebar ── */
  .sidebar {
    width: 240px;
    min-width: 240px;
    background: var(--surface);
    border-right: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    transition: width 0.2s, min-width 0.2s;
    overflow: hidden;
    z-index: 20;
  }
  .sidebar.closed { width: 48px; min-width: 48px; }

  .sb-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 14px 12px;
    border-bottom: 1px solid var(--border);
  }
  .brand { font-weight: 600; font-size: 0.9rem; white-space: nowrap; }

  .new-btn {
    display: flex;
    align-items: center;
    gap: 7px;
    margin: 10px 10px 6px;
    padding: 8px 12px;
    background: var(--surface-2);
    border-radius: 8px;
    font-size: 0.83rem;
    color: var(--text);
    transition: background 0.15s;
  }
  .new-btn:hover { background: var(--border); }

  .chat-list {
    flex: 1;
    overflow-y: auto;
    padding: 4px 8px;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .chat-item {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 9px;
    border-radius: 8px;
    color: var(--muted);
    font-size: 0.82rem;
    text-decoration: none;
    transition: background 0.12s, color 0.12s;
    cursor: pointer;
  }
  .chat-item:hover { background: var(--surface-2); color: var(--text); }
  /* active state via global — pages set a class or use :global([aria-current]) */
  .chat-title { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  .del-btn { color: var(--muted); opacity: 0; transition: opacity 0.12s; padding: 2px; }
  .chat-item:hover .del-btn { opacity: 1; }
  .del-btn:hover { color: var(--danger); }

  .sb-footer {
    display: flex;
    align-items: center;
    gap: 4px;
    padding: 10px 8px;
    border-top: 1px solid var(--border);
  }
  .row-btn { display: flex; align-items: center; gap: 6px; flex: 1; font-size: 0.82rem; text-decoration: none; }
  .icon-btn {
    padding: 7px;
    border-radius: 7px;
    color: var(--muted);
    transition: background 0.12s, color 0.12s;
  }
  .icon-btn:hover { background: var(--surface-2); color: var(--text); }

  .main { flex: 1; display: flex; flex-direction: column; overflow: hidden; }

  /* ── Backdrop ── */
  .backdrop { display: none; }

  /* Mobile hamburger is rendered by child pages via context */
  @media (max-width: 640px) {
    .sidebar {
      position: fixed;
      left: -280px;
      top: 0;
      height: 100dvh;
      width: 280px !important;
      min-width: 280px !important;
      z-index: 50;
      transition: left 0.22s cubic-bezier(0.4, 0, 0.2, 1);
    }
    .sidebar.closed { left: -280px; width: 280px !important; min-width: 280px !important; }
    .sidebar.drawer-open { left: 0; box-shadow: 4px 0 24px rgba(0,0,0,0.35); }

    .backdrop {
      display: block;
      position: fixed;
      inset: 0;
      background: rgba(0,0,0,0.45);
      z-index: 49;
    }
  }
</style>
