// Client-side API helpers
export const api = {
  async login(username: string, password: string) {
    const r = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    });
    return r.json();
  },

  async register(username: string, password: string) {
    const r = await fetch('/api/auth/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    });
    return r.json();
  },

  async logout() {
    await fetch('/api/auth/logout', { method: 'POST' });
  },

  async me() {
    const r = await fetch('/api/auth/me');
    return r.json();
  },

  async getChats() {
    const r = await fetch('/api/chats');
    return r.json();
  },

  async createChat(title: string, messages: any[] = []) {
    const r = await fetch('/api/chats', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, messages })
    });
    return r.json();
  },

  async getChat(id: number) {
    const r = await fetch(`/api/chats/${id}`);
    return r.json();
  },

  async updateChat(id: number, messages: any[], title?: string) {
    const r = await fetch(`/api/chats/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ messages, title })
    });
    return r.json();
  },

  async deleteChat(id: number) {
    const r = await fetch(`/api/chats/${id}`, { method: 'DELETE' });
    return r.json();
  },

  // Placeholder: streaming chat inference
  // Returns a ReadableStream of tokens from our backend
  // Backend intercepts <query> and <write> tags from thinking blocks
  streamChat(params: {
    chatId: number;
    messages: any[];
    model: string;
    files?: string[];
  }): ReadableStream<string> {
    const controller = new AbortController();
    return new ReadableStream({
      async start(ctrl) {
        try {
          const r = await fetch('/api/chat/stream', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(params),
            signal: controller.signal
          });
          if (!r.body) { ctrl.close(); return; }
          const reader = r.body.getReader();
          const dec = new TextDecoder();
          while (true) {
            const { done, value } = await reader.read();
            if (done) break;
            ctrl.enqueue(dec.decode(value, { stream: true }));
          }
          ctrl.close();
        } catch (e) {
          ctrl.error(e);
        }
      },
      cancel() { controller.abort(); }
    });
  }
};
