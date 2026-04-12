<script lang="ts">
  import { getContext } from 'svelte';
  import { Menu, Bot, Menu as MenuIcon } from '@lucide/svelte';

  const app: any = getContext('app');
</script>

<div class="empty-shell">
  <!-- Always-visible hamburger for mobile when no chat is selected -->
  <button class="hamburger" onclick={() => app.setDrawerOpen(true)} title="Open chats">
    <Menu size={18} />
  </button>

  <div class="empty-content">
    <Bot size={44} style="color: var(--muted)" />
    <p>No chat selected</p>
    <button class="new-btn" onclick={() => app.newChat()}>+ New chat</button>
  </div>
</div>

<style>
  .empty-shell {
    flex: 1;
    display: flex;
    flex-direction: column;
    height: 100%;
  }

  .hamburger {
    display: none;
    align-self: flex-start;
    color: var(--muted);
    padding: 10px 14px;
    transition: color 0.12s;
  }
  .hamburger:hover { color: var(--text); }

  .empty-content {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 14px;
    color: var(--muted);
    font-size: 0.9rem;
  }

  .new-btn {
    padding: 8px 20px;
    background: var(--accent);
    color: #fff;
    border-radius: 8px;
    font-size: 0.88rem;
    transition: background 0.15s;
  }
  .new-btn:hover { background: var(--accent-hover); }

  @media (max-width: 640px) {
    .hamburger { display: flex; }
  }
</style>
