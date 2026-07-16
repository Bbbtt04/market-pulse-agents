import React, { useCallback, useEffect, useState } from 'react';
import {
  ArrowLeft,
  Bot,
  ChevronDown,
  ChevronRight,
  Database,
  FileText,
  Folder,
  Globe2,
  Loader2,
  LogOut,
  Play,
  RefreshCw,
  SendHorizontal,
  Sparkles,
  Terminal,
} from 'lucide-react';

import {
  fetchRagDocumentChunks,
  fetchRagDocuments,
  fetchRagKnowledgeBases,
  fetchRagStatus,
  streamChatWithAgent,
} from './api';
import { supabase } from './supabaseClient';

const STARTER_PROMPTS = [
  '总结今天与 603629 相关的公开信息',
  '知识库里有哪些与算力主题相关的资料？',
  '这条公告的已知事实和不确定性分别是什么？',
];

function formatSource(match) {
  return `${match.source || '未知来源'} · ${match.chunk_index == null ? 'document' : `chunk ${match.chunk_index + 1}`}`;
}

function buildReasoningSummary({ modelThought, matches, externalResults, mode }) {
  const knowledgeCount = matches?.length || 0;
  const externalCount = externalResults?.length || 0;
  const evidenceDetail = knowledgeCount + externalCount
    ? `核验了 ${knowledgeCount} 条知识库证据和 ${externalCount} 条外部证据。`
    : '未获得足够直接的证据，回答会保留不确定性。';

  return [
    ...(modelThought?.trim() ? [{ title: '模型的分析思路', detail: modelThought.trim() }] : []),
    { title: '证据核验', detail: evidenceDetail },
    { title: '形成回答', detail: mode === 'model' ? '基于已选证据生成回答，并避免把推测当作事实。' : '模型不可用，因此只输出已检索到的证据摘要。' },
  ];
}

export function ChatPlaygroundPage({ session }) {
  const token = session.access_token;
  const [knowledgeBases, setKnowledgeBases] = useState([]);
  const [activeKnowledgeBaseId, setActiveKnowledgeBaseId] = useState('');
  const [documents, setDocuments] = useState([]);
  const [expandedDocuments, setExpandedDocuments] = useState({});
  const [chunksByDocument, setChunksByDocument] = useState({});
  const [messages, setMessages] = useState([]);
  const [query, setQuery] = useState('');
  const [ragStatus, setRagStatus] = useState(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  const loadKnowledgeBases = useCallback(async () => {
    setBusy('context');
    setError('');
    try {
      const [status, rows] = await Promise.all([fetchRagStatus(token), fetchRagKnowledgeBases(token)]);
      setRagStatus(status);
      setKnowledgeBases(rows);
      setActiveKnowledgeBaseId((current) => rows.some((item) => item.id === current) ? current : rows[0]?.id || '');
    } catch (loadError) {
      setError(loadError.message);
    } finally {
      setBusy('');
    }
  }, [token]);

  const loadDocuments = useCallback(async () => {
    if (!activeKnowledgeBaseId) {
      setDocuments([]);
      return;
    }
    try {
      const rows = await fetchRagDocuments(token, activeKnowledgeBaseId);
      setDocuments(rows);
      setExpandedDocuments({});
      setChunksByDocument({});
    } catch (loadError) {
      setError(loadError.message);
    }
  }, [activeKnowledgeBaseId, token]);

  useEffect(() => { loadKnowledgeBases(); }, [loadKnowledgeBases]);
  useEffect(() => { loadDocuments(); }, [loadDocuments]);

  async function toggleDocument(documentId) {
    const nextExpanded = !expandedDocuments[documentId];
    setExpandedDocuments((current) => ({ ...current, [documentId]: nextExpanded }));
    if (!nextExpanded || chunksByDocument[documentId]) return;
    try {
      const chunks = await fetchRagDocumentChunks(token, documentId);
      setChunksByDocument((current) => ({ ...current, [documentId]: chunks }));
    } catch (chunkError) {
      setError(chunkError.message);
    }
  }

  async function sendMessage(event) {
    event?.preventDefault();
    const message = query.trim();
    if (!message || busy === 'chat') return;
    const nextHistory = [...messages, { role: 'user', content: message }];
    setMessages([...nextHistory, {
      role: 'assistant',
      pending: true,
      statusText: '正在理解问题并梳理分析重点…',
      modelThought: '',
      answerDraft: '',
      toolCalls: [],
    }]);
    setQuery('');
    setBusy('chat');
    setError('');
    try {
      const result = await streamChatWithAgent(token, {
        message,
        history: messages.slice(-8).map(({ role, content }) => ({ role, content })),
        knowledge_base_id: activeKnowledgeBaseId || null,
        enable_web_search: true,
        enable_skills: true,
      }, (streamEvent) => {
        if (!['progress', 'tool_call', 'reasoning_delta', 'answer_delta'].includes(streamEvent.type)) return;
        setMessages((current) => {
          const last = current.at(-1);
          if (!last?.pending) return current;
          if (streamEvent.type === 'reasoning_delta') {
            return [...current.slice(0, -1), { ...last, modelThought: `${last.modelThought || ''}${streamEvent.delta || ''}` }];
          }
          if (streamEvent.type === 'answer_delta') {
            return [...current.slice(0, -1), { ...last, answerDraft: `${last.answerDraft || ''}${streamEvent.delta || ''}`, statusText: '正在流式生成回答…' }];
          }
          if (streamEvent.type === 'tool_call') {
            const toolCalls = last.toolCalls || [];
            const nextCall = {
              callId: streamEvent.call_id,
              title: streamEvent.title,
              status: streamEvent.status,
              detail: streamEvent.detail,
            };
            const existingIndex = toolCalls.findIndex((item) => item.callId === nextCall.callId);
            const nextToolCalls = existingIndex < 0
              ? [...toolCalls, nextCall]
              : toolCalls.map((item, index) => index === existingIndex ? nextCall : item);
            return [...current.slice(0, -1), { ...last, toolCalls: nextToolCalls, statusText: nextCall.detail || last.statusText }];
          }
          return [...current.slice(0, -1), { ...last, statusText: streamEvent.detail || last.statusText }];
        });
      });
      setMessages((current) => {
        const pending = current.at(-1);
        return [...current.slice(0, -1), {
        role: 'assistant',
        content: result.answer,
        matches: result.matches,
        externalResults: result.external_results,
        mode: result.answer_mode,
        reasoning: buildReasoningSummary({
          matches: result.matches,
          externalResults: result.external_results,
          mode: result.answer_mode,
          modelThought: pending?.modelThought,
        }),
        }];
      });
    } catch (chatError) {
      setMessages((current) => current.at(-1)?.pending ? current.slice(0, -2) : current.slice(0, -1));
      setError(chatError.message);
    } finally {
      setBusy('');
    }
  }

  const activeKnowledgeBase = knowledgeBases.find((item) => item.id === activeKnowledgeBaseId);
  const workspaceName = session.user.email?.split('@')[0] || 'market-pulse';

  return (
    <main className="playground-shell chat-playground-shell" aria-busy={Boolean(busy)}>
      <header className="playground-topbar">
        <div className="brand-row">
          <span className="brand-mark">MP</span>
          <div>
            <h1>Agent Playground</h1>
            <p>聊天测试与证据检索</p>
          </div>
        </div>
        <div className="top-actions">
          <button className="icon-text-button" onClick={() => { window.location.hash = '#/knowledge'; }} type="button"><Database size={16} />知识库</button>
          <button className="icon-text-button" onClick={() => { window.location.hash = ''; }} type="button"><ArrowLeft size={16} />返回工作台</button>
          <button className="icon-button" onClick={() => supabase.auth.signOut()} type="button" title="退出登录"><LogOut size={18} /></button>
        </div>
      </header>

      {error && <div className="global-error"><span>{error}</span></div>}
      <section className="playground-layout chat-playground-layout">
        <aside className="playground-tree" aria-label="RAG 上下文树">
          <div className="playground-panel-heading"><span>当前知识库</span><button className="icon-button compact" onClick={loadKnowledgeBases} title="刷新知识库" type="button"><RefreshCw size={15} /></button></div>
          <div className="context-tree">
            <div className="tree-root"><Folder size={16} /><span>market-pulse://user/{workspaceName}</span></div>
            <div className="tree-branch"><ChevronDown size={15} /><Folder size={15} /><span>rag</span></div>
            <div className="tree-children">
              {knowledgeBases.map((item) => (
                <div className="tree-node" key={item.id}>
                  <button className={activeKnowledgeBaseId === item.id ? 'active' : ''} onClick={() => setActiveKnowledgeBaseId(item.id)} type="button"><Database size={14} /><span>{item.name}</span><small>{item.document_count}</small></button>
                  {activeKnowledgeBaseId === item.id && documents.map((document) => (
                    <div className="tree-document" key={document.id}>
                      <button onClick={() => toggleDocument(document.id)} type="button">{expandedDocuments[document.id] ? <ChevronDown size={13} /> : <ChevronRight size={13} />}<FileText size={13} /><span>{document.title}</span><small>{document.chunk_count}</small></button>
                      {expandedDocuments[document.id] && (chunksByDocument[document.id] || []).map((chunk) => <div className="tree-chunk" key={chunk.id}><FileText size={12} /><span>chunk {chunk.chunk_index + 1}</span></div>)}
                    </div>
                  ))}
                </div>
              ))}
              {!knowledgeBases.length && <div className="tree-empty">暂无可用知识库</div>}
            </div>
          </div>
          <div className="playground-tree-footer"><span className={`status-dot ${ragStatus?.database_available ? 'ready' : ''}`} /><span>{ragStatus?.database_available ? `${ragStatus.embedding_model} · ${ragStatus.embedding_dimensions}d` : '正在检查 RAG 连接'}</span></div>
        </aside>

        <section className="playground-terminal chat-panel" aria-label="Agent 聊天">
          <div className="playground-panel-heading"><span><Bot size={15} />Chat Agent</span><code>{activeKnowledgeBase?.name || '未选择知识库'}</code></div>
          <div className="chat-scroll">
            {!messages.length && <div className="chat-welcome"><Sparkles size={22} /><strong>开始一次可审计的 Agent 问答</strong><p>回答会优先使用知识库，并在回答下方保留实际引用的证据。</p><div className="starter-prompts">{STARTER_PROMPTS.map((prompt) => <button key={prompt} onClick={() => setQuery(prompt)} type="button">{prompt}</button>)}</div></div>}
            {messages.map((message, index) => message.pending
              ? <article className="chat-message assistant pending" key={`${message.role}-${index}`}><div className="chat-message-label">Market Agent <small>分析中</small></div>{message.toolCalls?.length > 0 && <section className="live-tool-calls"><div>模型实际调用</div>{message.toolCalls.map((call) => <p className={call.status} key={call.callId}><strong>{call.title}</strong><span>{call.detail}</span></p>)}</section>}{message.modelThought && <section className="live-thinking"><div><Sparkles size={13} />基于证据的分析摘要</div><p>{message.modelThought}</p></section>}{message.answerDraft && <div className="chat-message-content stream-draft">{message.answerDraft}</div>}<div className="chat-typing"><Loader2 className="spin" size={15} />{message.statusText}</div></article>
              : <article className={`chat-message ${message.role}`} key={`${message.role}-${index}`}><div className="chat-message-label">{message.role === 'user' ? '你' : 'Market Agent'}{message.mode === 'grounded_fallback' && <small>证据摘要</small>}</div><div className="chat-message-content">{message.content}</div>{message.reasoning?.length > 0 && <details className="chat-reasoning" open><summary><Sparkles size={13} />思考与推理摘要</summary><ol>{message.reasoning.map((step) => <li key={step.title}><strong>{step.title}</strong><span>{step.detail}</span></li>)}</ol></details>}{(message.matches?.length > 0 || message.externalResults?.length > 0) && <div className="chat-citations">{message.matches?.slice(0, 4).map((match) => <span key={match.id} title={formatSource(match)}><FileText size={12} />{match.title}</span>)}{message.externalResults?.slice(0, 4).map((result, resultIndex) => <span key={`${result.kind}-${result.title}-${resultIndex}`} title={formatSource(result)}><Globe2 size={12} />{result.title}</span>)}</div>}</article>)}
          </div>
          <form className="chat-composer" onSubmit={sendMessage}>
            <textarea aria-label="向 Agent 提问" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="输入公司、公告或市场事件，开始测试 Chat Agent…" rows="2" />
            <div className="chat-composer-footer"><button className="primary-button" disabled={busy === 'chat' || !query.trim()} type="submit">{busy === 'chat' ? <Loader2 className="spin" size={16} /> : <SendHorizontal size={16} />}发送</button></div>
          </form>
        </section>
      </section>
    </main>
  );
}
