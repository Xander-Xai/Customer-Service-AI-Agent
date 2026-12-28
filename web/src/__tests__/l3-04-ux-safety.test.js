import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  fetchWithAuth: vi.fn(),
  getUserMe: vi.fn(),
  api: {
    sendChatStreamWithImage: vi.fn(),
    sendChat: vi.fn(),
    sendChatWithImage: vi.fn(),
  },
  state: {
    getSelectedFile: vi.fn(),
    getSessionId: vi.fn(() => 'sid-1'),
    getSessionToken: vi.fn(() => 'token-1'),
    isWaiting: vi.fn(() => false),
    setSelectedFile: vi.fn(),
    setWaiting: vi.fn(),
    addMessage: vi.fn(),
  },
  messages: {
    appendAssistantMessage: vi.fn(),
    appendSystemMessage: vi.fn(),
    appendUserMessage: vi.fn(),
    createStreamingMessage: vi.fn(),
    removeTypingIndicator: vi.fn(),
    showTypingIndicator: vi.fn(),
  },
  sessions: {
    loadSessionList: vi.fn(),
    updateSessionInfo: vi.fn(),
  },
  welcome: { hideWelcome: vi.fn() },
  toast: { showToast: vi.fn() },
}));

vi.mock('../auth/index.js', () => ({ fetchWithAuth: mocks.fetchWithAuth }));
vi.mock('../api/rest.js', () => ({ getUserMe: mocks.getUserMe }));
vi.mock('../api/index.js', () => ({ API: mocks.api }));
vi.mock('../state/chatState.js', () => mocks.state);
vi.mock('../chat/messages.js', () => mocks.messages);
vi.mock('../chat/sessions.js', () => mocks.sessions);
vi.mock('../chat/welcome.js', () => mocks.welcome);
vi.mock('../utils/toast.js', () => mocks.toast);

import { sendChatStream, sendChatStreamWithImage } from '../api/sse.js';
import { sendMessage } from '../chat/input.js';

function makeReader(chunks) {
  const queue = [...chunks];
  return {
    read: vi.fn().mockImplementation(async () => {
      if (!queue.length) return { done: true, value: undefined };
      return queue.shift();
    }),
  };
}

async function flushPromises() {
  await Promise.resolve();
  await Promise.resolve();
  await new Promise((resolve) => setTimeout(resolve, 0));
}

describe('L3-04 SSE and image fallback error safety', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    document.body.innerHTML = '';
  });

  it('calls onError only once when an SSE error event is followed by close without done', async () => {
    const encoder = new TextEncoder();
    const onError = vi.fn();

    mocks.fetchWithAuth.mockResolvedValue({
      ok: true,
      body: {
        getReader: () =>
          makeReader([
            {
              done: false,
              value: encoder.encode('data: {"type":"error","content":"stream failed"}\n\n'),
            },
          ]),
      },
    });

    sendChatStream('hello', 'sid-1', 'token-1', { onError });
    await flushPromises();

    expect(onError).toHaveBeenCalledTimes(1);
    expect(onError).toHaveBeenCalledWith('stream failed');
  });

  it('calls onError only once for multimodal SSE error followed by close without done', async () => {
    const encoder = new TextEncoder();
    const onError = vi.fn();

    mocks.fetchWithAuth.mockResolvedValue({
      ok: true,
      body: {
        getReader: () =>
          makeReader([
            {
              done: false,
              value: encoder.encode('data: {"type":"error","content":"image failed"}\n\n'),
            },
          ]),
      },
    });

    sendChatStreamWithImage('hello', new File(['x'], 'a.png', { type: 'image/png' }), 'sid', 't', {
      onError,
    });
    await flushPromises();

    expect(onError).toHaveBeenCalledTimes(1);
    expect(onError).toHaveBeenCalledWith('image failed');
  });

  it('fires multimodal REST fallback at most once even if onError is delivered twice', async () => {
    document.body.innerHTML = '<input id="chatInput" /><button id="btnSend"></button>';
    const input = document.getElementById('chatInput');
    input.value = 'analyze image';
    const file = new File(['x'], 'photo.png', { type: 'image/png' });
    let callbacks;
    mocks.state.getSelectedFile.mockReturnValue(file);
    mocks.api.sendChatStreamWithImage.mockImplementation((_q, _img, _sid, _tok, cbs) => {
      callbacks = cbs;
      return {};
    });
    mocks.api.sendChatWithImage.mockResolvedValue({
      response: 'image analyzed',
      session_id: 'sid-new',
      session_token: 'token-new',
    });

    sendMessage();
    expect(mocks.api.sendChatStreamWithImage).toHaveBeenCalledTimes(1);
    expect(callbacks).toBeDefined();

    callbacks.onError('first failure');
    callbacks.onError('second failure');
    await flushPromises();

    expect(mocks.api.sendChatWithImage).toHaveBeenCalledTimes(1);
  });
});

describe('L3-04 handoff silent polling safety', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.resetModules();
    document.body.innerHTML = '';
  });

  it('preserves selected ticket and unsent drafts when silent polling hits a transient error', async () => {
    document.body.innerHTML = `
      <ul id="ticketList"></ul><h2 id="ticketTitle"></h2><p id="ticketStatus"></p>
      <p id="ticketReason"></p><p id="ticketResolution"></p><ul id="messageList"></ul>
      <button id="claimTicketBtn"></button><button id="closeTicketBtn"></button>
      <button id="reopenTicketBtn"></button><form id="messageForm"></form>
      <textarea id="messageBody"></textarea><textarea id="resolutionText"></textarea>
      <section id="resolutionPanel"></section><p id="operationStatus"></p>
      <p id="actorLabel"></p><div id="customerCreate"></div><div id="staffQueueControls"></div>
      <h2 id="queueTitle"></h2><a id="adminNavLink"></a>
      <button id="refreshTicketsBtn"></button><select id="queueFilter"></select>
      <button id="createTicketBtn"></button><textarea id="handoffReason"></textarea>
      <button id="cancelCloseBtn"></button><button id="submitCloseBtn"></button>
      <div id="taskEpisode"></div>
    `;
    const ticket = { ticket_id: 'A-1', status: 'OPEN', reason: 'need help' };
    const messages = { ok: true, json: async () => ({ messages: [] }) };
    const ticketReply = { ok: true, json: async () => ticket };
    const listReply = { ok: true, json: async () => ({ tickets: [ticket] }) };
    const transientFailure = {
      ok: false,
      status: 503,
      json: async () => ({ detail: 'temporary' }),
    };
    let poll = null;

    mocks.fetchWithAuth.mockReset();
    mocks.fetchWithAuth
      .mockResolvedValueOnce(listReply)
      .mockResolvedValueOnce(ticketReply)
      .mockResolvedValueOnce(messages)
      .mockResolvedValueOnce(listReply)
      .mockResolvedValueOnce(ticketReply)
      .mockResolvedValueOnce(transientFailure);
    const setIntervalSpy = vi.spyOn(globalThis, 'setInterval').mockImplementation((callback) => {
      poll = callback;
      return 1;
    });

    mocks.getUserMe.mockResolvedValue({ user_id: 'u-1', username: 'agent1', role: 'agent' });
    await import('../handoffs.js');
    document.dispatchEvent(new Event('DOMContentLoaded'));
    await flushPromises();
    await flushPromises();

    expect(document.getElementById('ticketTitle').textContent).toContain('A-1');
    document.getElementById('messageBody').value = 'unsent draft';
    document.getElementById('resolutionText').value = 'draft resolution';

    expect(poll).toBeTypeOf('function');
    poll();
    await flushPromises();
    await flushPromises();

    expect(document.getElementById('ticketTitle').textContent).toContain('A-1');
    expect(document.getElementById('messageBody').value).toBe('unsent draft');
    expect(document.getElementById('resolutionText').value).toBe('draft resolution');
    setIntervalSpy.mockRestore();
  });
});
