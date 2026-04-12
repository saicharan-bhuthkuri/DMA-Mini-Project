<script lang="ts">
  import { goto } from '$app/navigation';
  import { onMount } from 'svelte';
  import { api } from '$lib/api';

  let mode = $state<'login' | 'register'>('login');
  let username = $state('');
  let password = $state('');
  let error = $state('');
  let loading = $state(false);

  onMount(async () => {
    const { user } = await api.me();
    if (user) goto('/chat');
  });

  async function submit() {
    error = '';
    loading = true;
    try {
      if (mode === 'login') {
        const data = await api.login(username, password);
        if (data.error) { error = data.error; return; }
        goto('/chat');
      } else {
        const data = await api.register(username, password);
        if (data.error) { error = data.error; return; }
        // auto-login after register
        const login = await api.login(username, password);
        if (login.error) { error = login.error; return; }
        goto('/chat');
      }
    } finally {
      loading = false;
    }
  }

  function handleKey(e: KeyboardEvent) {
    if (e.key === 'Enter') submit();
  }
</script>

<div class="page">
  <div class="card">
    <h1>RAG Studio</h1>
    <p class="sub">Agentic retrieval-augmented generation</p>

    <div class="tabs">
      <button class:active={mode === 'login'} onclick={() => { mode = 'login'; error = ''; }}>Login</button>
      <button class:active={mode === 'register'} onclick={() => { mode = 'register'; error = ''; }}>Register</button>
    </div>

    <input
      type="text"
      placeholder="Username"
      bind:value={username}
      onkeydown={handleKey}
      autocomplete="username"
    />
    <input
      type="password"
      placeholder="Password"
      bind:value={password}
      onkeydown={handleKey}
      autocomplete={mode === 'login' ? 'current-password' : 'new-password'}
    />

    {#if error}
      <p class="error">{error}</p>
    {/if}

    <button class="btn-primary" onclick={submit} disabled={loading}>
      {loading ? '...' : mode === 'login' ? 'Sign in' : 'Create account'}
    </button>
  </div>
</div>

<style>
  .page {
    min-height: 100vh;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 16px;
  }

  .card {
    width: 100%;
    max-width: 360px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 32px 24px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }

  h1 { font-size: 1.25rem; font-weight: 600; }

  .sub { color: var(--muted); font-size: 0.8rem; margin-top: -6px; }

  .tabs {
    display: flex;
    gap: 4px;
    background: var(--surface-2);
    border-radius: 8px;
    padding: 3px;
    margin: 4px 0;
  }

  .tabs button {
    flex: 1;
    padding: 6px;
    border-radius: 6px;
    color: var(--muted);
    font-size: 0.85rem;
    transition: background 0.15s, color 0.15s;
  }

  .tabs button.active {
    background: var(--surface);
    color: var(--text);
    box-shadow: 0 1px 3px rgba(0,0,0,0.2);
  }

  .error {
    color: var(--danger);
    font-size: 0.8rem;
  }

  .btn-primary {
    background: var(--accent);
    color: #fff;
    padding: 9px;
    border-radius: 8px;
    font-size: 0.9rem;
    font-weight: 500;
    transition: background 0.15s, opacity 0.15s;
    margin-top: 4px;
  }

  .btn-primary:hover:not(:disabled) { background: var(--accent-hover); }
  .btn-primary:disabled { opacity: 0.5; cursor: default; }
</style>
