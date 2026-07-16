import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  Activity,
  ArrowLeft,
  AlertTriangle,
  Bell,
  BookOpen,
  CalendarDays,
  Check,
  ChevronDown,
  ChevronRight,
  Database,
  ExternalLink,
  FileText,
  Folder,
  Github,
  Loader2,
  LogOut,
  Mail,
  Newspaper,
  Play,
  Plus,
  RefreshCw,
  Search,
  Settings,
  ShieldCheck,
  Terminal,
  Trash2,
} from 'lucide-react';

import {
  addWatchlistStock,
  deleteWatchlistStock,
  fetchDebugEvidence,
  debugSourceCollection,
  fetchCollectionBatch,
  ingestCollectionBatch,
  fetchPremarketToday,
  fetchWatchlist,
  runWatchlist,
  searchMarketStocks,
  updateNotificationSettings,
  fetchRagKnowledgeBases,
  fetchRagStatus,
  fetchRagDocuments,
  fetchRagDocumentChunks,
  reindexRagKnowledgeBase,
  searchRag,
  fetchRagTrace,
} from './api';
import {
  defaultAdminEmail,
  defaultAdminPassword,
  hasSupabaseConfig,
  supabase,
  refreshAccessToken,
  supabaseAnonKey,
  supabaseUrl,
} from './supabaseClient';
import './styles.css';
import { ChatPlaygroundPage } from './ChatPlaygroundPage';

function todayInShanghai() {
  const now = new Date();
  const shanghai = new Date(now.getTime() + 8 * 60 * 60 * 1000);
  return shanghai.toISOString().slice(0, 10);
}

function statusText(status) {
  return {
    running: '运行中',
    completed: '已完成',
    degraded: '有降级',
    failed: '失败',
  }[status] || '未运行';
}

function requestStatusText(busy, searchingStocks) {
  if (busy === 'refresh') return '正在加载自选股和盘前数据...';
  if (busy === 'add') return '正在添加自选股...';
  if (busy === 'run') return '正在运行盘前任务...';
  if (busy === 'evidence') return '正在加载资料库...';
  if (busy === 'notification') return '正在保存通知设置...';
  if (busy?.startsWith('delete:')) return '正在删除自选股...';
  if (searchingStocks) return '正在搜索股票...';
  return '';
}

function App() {
  const [session, setSession] = useState(null);
  const [loading, setLoading] = useState(true);
  const [route, setRoute] = useState(window.location.hash);

  useEffect(() => {
    if (!supabase) {
      setLoading(false);
      return undefined;
    }

    let mounted = true;
    supabase.auth.getSession().then(({ data }) => {
      if (mounted) {
        setSession(data.session);
        setLoading(false);
      }
    });
    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      setSession(nextSession);
      setLoading(false);
    });
    return () => {
      mounted = false;
      subscription.unsubscribe();
    };
  }, []);

  useEffect(() => {
    const handleHashChange = () => setRoute(window.location.hash);
    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, []);

  if (loading) {
    return (
      <main className="center-stage">
        <Loader2 className="spin" size={24} />
      </main>
    );
  }

  if (!hasSupabaseConfig) {
    return <ConfigMissing />;
  }

  if (!session) {
    return <AuthPanel />;
  }

  if (route === '#/knowledge') {
    return <KnowledgeBasePage session={session} />;
  }
  if (route === '#/crawler-debug') {
    return <SourceCollectionDebugPage session={session} />;
  }
  if (route === '#/playground') {
    return <ChatPlaygroundPage session={session} />;
  }

  return <UserPortal session={session} />;
}

function ConfigMissing() {
  return (
    <main className="auth-shell">
      <section className="auth-panel">
        <div className="brand-row">
          <span className="brand-mark">MP</span>
          <div>
            <h1>盘前自选股工作台</h1>
            <p>缺少 Supabase 前端环境变量</p>
          </div>
        </div>
        <div className="notice error">
          <AlertTriangle size={18} />
          <span>请配置 VITE_SUPABASE_URL 和 VITE_SUPABASE_ANON_KEY，或使用 VITE_SUPABASE_PUBLISHABLE_KEY。</span>
        </div>
      </section>
    </main>
  );
}

function RagPlaygroundPage({ session }) {
  const token = session.access_token;
  const [knowledgeBases, setKnowledgeBases] = useState([]);
  const [activeKnowledgeBaseId, setActiveKnowledgeBaseId] = useState('');
  const [documents, setDocuments] = useState([]);
  const [expandedDocuments, setExpandedDocuments] = useState({});
  const [chunksByDocument, setChunksByDocument] = useState({});
  const [selectedChunk, setSelectedChunk] = useState(null);
  const [query, setQuery] = useState('');
  const [history, setHistory] = useState([]);
  const [activeRun, setActiveRun] = useState(null);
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
      setSelectedChunk(null);
    } catch (loadError) {
      setError(loadError.message);
    }
  }, [activeKnowledgeBaseId, token]);

  useEffect(() => {
    loadKnowledgeBases();
  }, [loadKnowledgeBases]);

  useEffect(() => {
    loadDocuments();
  }, [loadDocuments]);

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

  async function runSearch(event) {
    event.preventDefault();
    const normalizedQuery = query.trim();
    if (!normalizedQuery) return;
    setBusy('search');
    setError('');
    try {
      const result = await searchRag(token, {
        query: normalizedQuery,
        limit: 8,
      });
      const trace = await fetchRagTrace(token, result.trace_id).catch(() => null);
      const run = {
        id: result.trace_id,
        query: normalizedQuery,
        matches: result.matches || [],
        trace,
        createdAt: new Date().toISOString(),
      };
      setActiveRun(run);
      setHistory((current) => [run, ...current].slice(0, 8));
    } catch (searchError) {
      setError(searchError.message);
    } finally {
      setBusy('');
    }
  }

  const activeKnowledgeBase = knowledgeBases.find((item) => item.id === activeKnowledgeBaseId);
  const workspaceName = session.user.email?.split('@')[0] || 'market-pulse';
  const agentSteps = activeRun?.trace?.steps?.length
    ? activeRun.trace.steps.map((step) => ({
      name: step.name,
      detail: formatTraceStep(step),
      status: step.status,
    }))
    : activeRun
      ? [
        { name: '混合召回', detail: `最终返回 ${activeRun.matches.length} 条片段`, status: 'completed' },
        { name: 'Qwen3 重排', detail: '按相关性输出最终上下文', status: 'completed' },
      ]
      : [
        { name: '等待检索请求', detail: '输入主题、公司或公告关键词', status: 'waiting' },
        { name: '上下文树已挂载', detail: `${knowledgeBases.length} 个知识库`, status: 'completed' },
      ];

  return (
    <main className="playground-shell" aria-busy={Boolean(busy)}>
      <header className="playground-topbar">
        <div className="brand-row">
          <span className="brand-mark">MP</span>
          <div>
            <h1>RAG Playground</h1>
            <p>检索过程与上下文可视化</p>
          </div>
        </div>
        <div className="top-actions">
          <button className="icon-text-button" onClick={() => { window.location.hash = '#/knowledge'; }} type="button"><Database size={16} />知识库</button>
          <button className="icon-text-button" onClick={() => { window.location.hash = ''; }} type="button"><ArrowLeft size={16} />返回工作台</button>
          <button className="icon-button" onClick={() => supabase.auth.signOut()} type="button" title="退出登录"><LogOut size={18} /></button>
        </div>
      </header>

      {error && <div className="global-error"><AlertTriangle size={18} /><span>{error}</span></div>}
      {busy === 'context' && <div className="request-status"><Loader2 className="spin" size={16} /><span>正在挂载 RAG 上下文树...</span></div>}
      <form className="playground-querybar" onSubmit={runSearch}>
        <span>$</span>
        <input aria-label="检索请求" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="输入任何主题、公司、公告或市场事件" />
        <button className="icon-button" disabled={busy === 'search' || !query.trim()} title="执行全库检索" type="submit">{busy === 'search' ? <Loader2 className="spin" size={17} /> : <Play size={17} />}</button>
      </form>

      <section className="playground-layout">
        <aside className="playground-tree" aria-label="RAG 上下文树">
          <div className="playground-panel-heading"><span>当前知识库</span><button className="icon-button compact" onClick={loadKnowledgeBases} title="刷新知识库" type="button"><RefreshCw size={15} /></button></div>
          <div className="context-tree">
            <div className="tree-root"><Folder size={16} /><span>market-pulse://user/{workspaceName}</span></div>
            <div className="tree-branch"><ChevronDown size={15} /><Folder size={15} /><span>rag</span></div>
            <div className="tree-children">
              {knowledgeBases.map((item) => (
                <div className="tree-node" key={item.id}>
                  <button className={activeKnowledgeBaseId === item.id ? 'active' : ''} onClick={() => setActiveKnowledgeBaseId(item.id)} type="button">
                    <Database size={14} /><span>{item.name}</span><small>{item.document_count}</small>
                  </button>
                  {activeKnowledgeBaseId === item.id && documents.map((document) => (
                    <div className="tree-document" key={document.id}>
                      <button onClick={() => toggleDocument(document.id)} type="button">
                        {expandedDocuments[document.id] ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                        <FileText size={13} /><span>{document.title}</span><small>{document.chunk_count}</small>
                      </button>
                      {expandedDocuments[document.id] && (chunksByDocument[document.id] || []).map((chunk) => (
                        <button className={`tree-chunk ${selectedChunk?.id === chunk.id ? 'active' : ''}`} key={chunk.id} onClick={() => setSelectedChunk(chunk)} title="查看 Chunk 原文" type="button"><FileText size={12} /><span>chunk {chunk.chunk_index + 1}</span></button>
                      ))}
                    </div>
                  ))}
                </div>
              ))}
              {!knowledgeBases.length && <div className="tree-empty">暂无可用知识库</div>}
            </div>
          </div>
          <div className="playground-tree-footer"><span className={`status-dot ${ragStatus?.database_available ? 'ready' : ''}`} /><span>{ragStatus?.database_available ? `${ragStatus.embedding_model} · ${ragStatus.embedding_dimensions}d` : '正在检查 RAG 连接'}</span></div>
        </aside>

        <section className="playground-terminal" aria-label="检索终端">
          <div className="playground-panel-heading"><span><Terminal size={15} />Terminal</span><code>{activeKnowledgeBase?.name || '未选择知识库'}</code></div>
          <div className="terminal-scroll">
            {!history.length && <div className="terminal-welcome"><strong>market-pulse rag console</strong><p>输入检索请求，查看真实的混合召回和重排结果。</p></div>}
            {history.map((run) => (
              <section className="terminal-run" key={run.id}>
                <div className="terminal-command"><span>$</span><code>rag.search --query &quot;{run.query}&quot;</code></div>
                <div className="terminal-result-line">trace {run.id} · {run.matches.length} matches · {formatDateTime(run.createdAt)}</div>
                <div className="terminal-matches">
                  {run.matches.map((match) => (
                    <article className="terminal-match" key={match.id}>
                      <div><strong>{match.title}</strong><span>{formatPercent(match.similarity)}</span></div>
                      <p>{match.content}</p>
                      <small>{match.source} · {match.chunk_index == null ? 'document' : `chunk ${match.chunk_index + 1}`} · dense {formatScore(match.dense_score)} · lexical {formatScore(match.lexical_score)} · rerank {formatScore(match.rerank_score)}</small>
                    </article>
                  ))}
                  {!run.matches.length && <div className="terminal-empty">本次没有检索到匹配上下文。</div>}
                </div>
              </section>
            ))}
          </div>
        </section>

        <aside className="playground-agent" aria-label="Agent 执行面板">
          <div className="playground-panel-heading"><span><Activity size={15} />Agent</span><span className={`agent-state ${busy === 'search' ? 'running' : ''}`}>{busy === 'search' ? 'Running' : 'Ready'}</span></div>
          <div className="agent-run-summary"><strong>{activeRun ? activeRun.query : '等待请求'}</strong><span>{activeRun ? `Trace ${activeRun.id}` : 'Qwen3 混合召回与重排'}</span></div>
          <ol className="agent-timeline">
            {agentSteps.map((step, index) => <li key={`${step.name}-${index}`}><span className={`agent-step-dot ${step.status}`} /><div><strong>{step.name}</strong><small>{step.detail}</small></div></li>)}
          </ol>
          <section className="agent-context">
            {selectedChunk && <section className="chunk-inspector">
              <div className="chunk-inspector-heading"><strong>Chunk {selectedChunk.chunk_index + 1}</strong><small>{selectedChunk.token_count} tokens</small></div>
              <pre>{selectedChunk.content}</pre>
            </section>}
            <div className="agent-context-heading"><span>Selected context</span><small>{activeRun?.matches.length || 0}</small></div>
            {activeRun?.matches.map((match) => <button key={match.id} type="button" onClick={() => setQuery(match.content)}><FileText size={14} /><span>{match.title}</span></button>)}
            {!activeRun && <p>检索完成后，这里会列出实际进入上下文的片段。</p>}
          </section>
        </aside>
      </section>
    </main>
  );
}

function KnowledgeBasePage({ session }) {
  const token = session.access_token;
  const [knowledgeBases, setKnowledgeBases] = useState([]);
  const [activeKnowledgeBaseId, setActiveKnowledgeBaseId] = useState('');
  const [documents, setDocuments] = useState([]);
  const [activeDocumentId, setActiveDocumentId] = useState('');
  const [documentQuery, setDocumentQuery] = useState('');
  const [searchQuery, setSearchQuery] = useState('603629 利通电子');
  const [stockCode, setStockCode] = useState('603629');
  const [searchResults, setSearchResults] = useState([]);
  const [trace, setTrace] = useState(null);
  const [ragStatus, setRagStatus] = useState(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  const loadKnowledgeBases = useCallback(async () => {
    setBusy('knowledge');
    setError('');
    try {
      const status = await fetchRagStatus(token);
      setRagStatus(status);
      const rows = await fetchRagKnowledgeBases(token);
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
    setBusy('documents');
    setError('');
    try {
      const rows = await fetchRagDocuments(token, activeKnowledgeBaseId, documentQuery.trim());
      setDocuments(rows);
      setActiveDocumentId((current) => rows.some((item) => item.id === current) ? current : rows[0]?.id || '');
    } catch (loadError) {
      setError(loadError.message);
    } finally {
      setBusy('');
    }
  }, [activeKnowledgeBaseId, documentQuery, token]);

  useEffect(() => {
    loadKnowledgeBases();
  }, [loadKnowledgeBases]);

  useEffect(() => {
    loadDocuments();
  }, [loadDocuments]);

  async function handleRagSearch(event) {
    event.preventDefault();
    const query = searchQuery.trim();
    if (!query) return;
    setBusy('rag-search');
    setError('');
    try {
      const result = await searchRag(token, {
        query,
        stockCode: stockCode.trim(),
        knowledgeBaseId: activeKnowledgeBaseId,
        limit: 8,
      });
      setSearchResults(result.matches || []);
      setTrace(await fetchRagTrace(token, result.trace_id).catch(() => null));
    } catch (searchError) {
      setError(searchError.message);
      setSearchResults([]);
      setTrace(null);
    } finally {
      setBusy('');
    }
  }

  async function handleReindex() {
    if (!activeKnowledgeBaseId) return;
    setBusy('reindex');
    setError('');
    try {
      const result = await reindexRagKnowledgeBase(token, activeKnowledgeBaseId);
      if (result.status !== 'completed') {
        throw new Error(result.error || '向量重建未完成');
      }
      await Promise.all([loadKnowledgeBases(), loadDocuments()]);
    } catch (reindexError) {
      setError(reindexError.message);
    } finally {
      setBusy('');
    }
  }

  const activeKnowledgeBase = knowledgeBases.find((item) => item.id === activeKnowledgeBaseId);
  const activeDocument = documents.find((item) => item.id === activeDocumentId);

  return (
    <main className="app-shell knowledge-shell" aria-busy={Boolean(busy)}>
      <header className="topbar">
        <div className="brand-row">
          <span className="brand-mark">MP</span>
          <div>
            <h1>RAG 知识库</h1>
            <p>{session.user.email}</p>
          </div>
        </div>
        <div className="top-actions">
          <button className="icon-text-button" onClick={() => { window.location.hash = '#/playground'; }} type="button"><Terminal size={16} />Playground</button>
          <button className="icon-text-button" onClick={() => { window.location.hash = ''; }} type="button">
            <ArrowLeft size={16} />
            返回工作台
          </button>
          <button className="icon-button" onClick={() => supabase.auth.signOut()} type="button" title="退出">
            <LogOut size={18} />
          </button>
        </div>
      </header>

      {busy && (
        <div className="request-status" role="status" aria-live="polite">
          <Loader2 className="spin" size={16} />
          <span>{busy === 'rag-search' ? '正在执行混合检索和重排...' : busy === 'reindex' ? '正在重新切块并生成 Qwen3 向量...' : '正在加载 RAG 知识库...'}</span>
        </div>
      )}
      {error && <div className="global-error"><AlertTriangle size={18} /><span>{error}</span></div>}
      {ragStatus && (
        <div className={`rag-status-banner ${ragStatus.database_available ? 'ready' : 'warning'}`} role="status">
          <span className="status-dot" />
          <span>
            {ragStatus.database_available
              ? `RAG 已连接 · ${ragStatus.embedding_model} · ${ragStatus.embedding_dimensions}d · ${ragStatus.reranker_model} · 候选池 ${ragStatus.candidate_k} · ${ragStatus.knowledge_base_count} 个知识库`
              : `RAG 数据库未就绪：${ragStatus.error || '请执行 Supabase RAG 迁移脚本'}`}
          </span>
        </div>
      )}

      <section className="knowledge-layout">
        <aside className="panel knowledge-sidebar">
          <div className="panel-heading">
            <div>
              <h2>知识库</h2>
              <p>{knowledgeBases.length} 个库</p>
            </div>
            <BookOpen size={18} />
          </div>
          <div className="knowledge-list">
            {knowledgeBases.map((item) => (
              <button
                className={`knowledge-card ${activeKnowledgeBaseId === item.id ? 'active' : ''}`}
                key={item.id}
                onClick={() => setActiveKnowledgeBaseId(item.id)}
                type="button"
              >
                <span className="knowledge-card-icon"><Database size={16} /></span>
                <span>
                  <strong>{item.name}</strong>
                  <small>{item.document_count} 文档 · {item.chunk_count} 分块</small>
                  <em>{item.embedding_model} / {item.embedding_dimensions}d</em>
                </span>
              </button>
            ))}
            {!knowledgeBases.length && <div className="empty-state large"><BookOpen size={22} /><span>暂无知识库，请先运行一次自选股盘前任务。</span></div>}
          </div>
        </aside>

        <section className="panel knowledge-documents">
          <div className="panel-heading">
            <div>
              <h2>{activeKnowledgeBase?.name || '文档库'}</h2>
              <p>{activeKnowledgeBase?.description || '查看入库文档、切块和来源。'}</p>
            </div>
            <div className="top-actions">
              <button className="icon-text-button" onClick={handleReindex} disabled={Boolean(busy) || !activeKnowledgeBaseId} type="button">
                {busy === 'reindex' ? <Loader2 className="spin" size={16} /> : <RefreshCw size={16} />}
                重建向量
              </button>
              <button className="icon-button" onClick={loadDocuments} disabled={busy === 'documents'} type="button" title="刷新文档">
                {busy === 'documents' ? <Loader2 className="spin" size={17} /> : <RefreshCw size={17} />}
              </button>
            </div>
          </div>
          <label>
            搜索文档
            <div className="search-box">
              <Search size={16} />
              <input value={documentQuery} onChange={(event) => setDocumentQuery(event.target.value)} placeholder="标题、来源、正文或股票代码" />
            </div>
          </label>
          <div className="knowledge-doc-layout">
            <div className="document-list">
              {documents.map((document) => (
                <button className={`document-row ${activeDocumentId === document.id ? 'active' : ''}`} key={document.id} onClick={() => setActiveDocumentId(document.id)} type="button">
                  <FileText size={16} />
                  <span>
                    <strong>{document.title}</strong>
                    <em>{document.source} · {document.chunk_count} 分块 · {document.status}</em>
                    <small>{(document.stock_codes || []).join('、') || '未关联股票'} · {formatDateTime(document.published_at || document.created_at)}</small>
                  </span>
                </button>
              ))}
              {!documents.length && <div className="empty-state large">当前知识库暂无文档</div>}
            </div>
            {activeDocument ? (
              <article className="document-detail">
                <div className="detail-title">
                  <h3>{activeDocument.title}</h3>
                  {activeDocument.url && <a className="source-link" href={activeDocument.url} target="_blank" rel="noreferrer"><ExternalLink size={14} />原文</a>}
                </div>
                <dl className="evidence-meta">
                  <div><dt>来源</dt><dd>{activeDocument.source}</dd></div>
                  <div><dt>类型</dt><dd>{activeDocument.source_type}</dd></div>
                  <div><dt>状态</dt><dd>{activeDocument.status}</dd></div>
                  <div><dt>分块</dt><dd>{activeDocument.chunk_count}</dd></div>
                  <div><dt>股票</dt><dd>{(activeDocument.stock_codes || []).join('、') || '-'}</dd></div>
                  <div><dt>Checksum</dt><dd>{activeDocument.checksum}</dd></div>
                </dl>
                <pre>{activeDocument.raw_text || '暂无正文'}</pre>
              </article>
            ) : <div className="empty-state large">选择一个文档查看正文</div>}
          </div>
        </section>

        <aside className="panel rag-debug-panel">
          <div className="panel-heading">
            <div>
              <h2>检索调试</h2>
              <p>查看向量召回和 LangGraph trace</p>
            </div>
            <Activity size={18} />
          </div>
          <form className="rag-search-form" onSubmit={handleRagSearch}>
            <label>
              查询
              <input value={searchQuery} onChange={(event) => setSearchQuery(event.target.value)} placeholder="股票、公告、主题" />
            </label>
            <label>
              股票代码
              <input value={stockCode} onChange={(event) => setStockCode(event.target.value)} placeholder="可选，例如 603629" />
            </label>
            <button className="primary-button" disabled={busy === 'rag-search' || !activeKnowledgeBaseId} type="submit">
              {busy === 'rag-search' ? <Loader2 className="spin" size={16} /> : <Search size={16} />}
              执行检索
            </button>
          </form>
          <div className="rag-result-list">
            {searchResults.map((item) => (
              <article className="rag-result" key={item.id}>
                <div className="rag-result-heading">
                  <strong>{item.title}</strong>
                  <span>{formatPercent(item.similarity)}</span>
                </div>
                <p>{item.content}</p>
                <small>{item.source} · chunk {item.chunk_index} · {(item.stock_codes || []).join('、') || '未关联股票'}</small>
                <small>
                  dense {item.dense_score == null ? '-' : item.dense_score.toFixed(3)} · lexical {item.lexical_score == null ? '-' : item.lexical_score.toFixed(3)} · RRF {item.rrf_score == null ? '-' : item.rrf_score.toFixed(4)} · rerank {item.rerank_score == null ? '-' : item.rerank_score.toFixed(3)}
                </small>
              </article>
            ))}
            {!searchResults.length && <div className="empty-state">执行检索后显示召回片段</div>}
          </div>
          {trace && (
            <section className="trace-panel">
              <div className="trace-heading"><span>Trace</span><code>{trace.trace_id}</code></div>
              {trace.steps.map((step) => (
                <div className="trace-step" key={`${step.name}-${step.started_at}`}>
                  <span className={`trace-dot ${step.status}`} />
                  <div><strong>{step.name}</strong><small>{step.status} · {formatDateTime(step.finished_at || step.started_at)}</small></div>
                </div>
              ))}
            </section>
          )}
        </aside>
      </section>
    </main>
  );
}

function formatPercent(value) {
  return typeof value === 'number' ? `${(value * 100).toFixed(1)}%` : '-';
}

function formatTraceStep(step) {
  const output = step.output_summary || {};
  const counts = Object.entries(output)
    .filter(([, value]) => typeof value === 'number')
    .slice(0, 2)
    .map(([key, value]) => `${key}: ${value}`);
  if (counts.length) return counts.join(' · ');
  if (step.error) return step.error;
  return formatDateTime(step.finished_at || step.started_at);
}

function SourceCollectionDebugPage({ session }) {
  const token = session.access_token;
  const [tradingDate, setTradingDate] = useState(todayInShanghai());
  const [result, setResult] = useState(null);
  const [batchResult, setBatchResult] = useState(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    const batchId = window.localStorage.getItem('market-pulse:last-collection-batch');
    if (!batchId) return;
    let active = true;
    setBusy('restore');
    fetchCollectionBatch(token, batchId)
      .then((batch) => {
        if (!active) return;
        setBatchResult(batch);
        setTradingDate(batch.trading_date);
        setResult({
          trace_id: batch.trace_id,
          trading_date: batch.trading_date,
          window: {
            trading_date: batch.trading_date,
            window_start: batch.window_start,
            window_end: batch.window_end,
          },
          sources: batch.sources || [],
          evidence: batch.evidence || [],
          assignments: {},
          agent_used: false,
          warnings: [],
          batch_id: batch.id,
          batch_status: batch.status,
        });
      })
      .catch(() => window.localStorage.removeItem('market-pulse:last-collection-batch'))
      .finally(() => { if (active) setBusy(''); });
    return () => { active = false; };
  }, [token]);

  async function runCollection(event) {
    event.preventDefault();
    setBusy('collect');
    setError('');
    try {
      const freshToken = await refreshAccessToken();
      const next = await debugSourceCollection(freshToken, {
        trading_date: tradingDate || undefined,
      });
      setResult(next);
      setBatchResult(null);
      if (next.batch_id) window.localStorage.setItem('market-pulse:last-collection-batch', next.batch_id);
    } catch (runError) {
      setError(runError.message);
      setResult(null);
    } finally {
      setBusy('');
    }
  }

  async function writeBatchToKnowledgeBase() {
    if (!result?.batch_id) return;
    const confirmed = window.confirm(`确认将本批次 ${result.evidence.length} 条结构化证据整批写入知识库？重复内容会自动跳过。`);
    if (!confirmed) return;
    setBusy('ingest');
    setError('');
    try {
      const freshToken = await refreshAccessToken();
      const batch = await ingestCollectionBatch(freshToken, result.batch_id);
      setBatchResult(batch);
      setResult((current) => ({ ...current, batch_status: batch.status }));
      if (batch.status === 'failed') setError(batch.error || '知识库入库失败');
    } catch (ingestError) {
      setError(ingestError.message);
    } finally {
      setBusy('');
    }
  }

  const effectiveBatchStatus = batchResult?.status || result?.batch_status;
  const batchStatusText = {
    awaiting_review: '待审核',
    ingesting: '写入中',
    completed: '已入库',
    failed: '入库失败',
  }[effectiveBatchStatus] || '未暂存';
  const canIngest = result?.batch_id && ['awaiting_review', 'failed'].includes(effectiveBatchStatus);

  return (
    <main className="app-shell crawler-debug-shell" aria-busy={Boolean(busy)}>
      <header className="topbar">
        <div className="brand-row">
          <span className="brand-mark">MP</span>
          <div>
            <h1>全渠道新闻采集</h1>
            <p>{session.user.email} · 只抓取原始新闻，不调用 LLM，不消耗 token</p>
          </div>
        </div>
        <div className="top-actions">
          <button className="icon-text-button" onClick={() => { window.location.hash = ''; }} type="button"><ArrowLeft size={16} />返回工作台</button>
          <button className="icon-text-button" onClick={() => { window.location.hash = '#/knowledge'; }} type="button"><Database size={16} />RAG 知识库</button>
          <button className="icon-button" onClick={() => supabase.auth.signOut()} type="button" title="退出"><LogOut size={18} /></button>
        </div>
      </header>

      {busy && <div className="request-status" role="status" aria-live="polite"><Loader2 className="spin" size={16} /><span>{busy === 'ingest' ? '正在整批切块并生成 Qwen3 向量...' : '正在逐个调用新闻源并暂存审核批次...'}</span></div>}
      {error && <div className="global-error"><AlertTriangle size={18} /><span>{error}</span></div>}

      <section className="crawler-debug-controls panel">
        <div className="panel-heading">
          <div><h2>盘前全量采集</h2><p>抓取上个交易日收盘后至当天开盘前的全部渠道新闻；盘前 Agent 在工作台单独运行。</p></div>
          <Activity size={18} />
        </div>
        <form className="crawler-debug-form" onSubmit={runCollection}>
          <label>盘前日期<input type="date" value={tradingDate} onChange={(event) => setTradingDate(event.target.value)} /></label>
          <button className="primary-button" disabled={Boolean(busy)} type="submit">{busy === 'collect' ? <Loader2 className="spin" size={16} /> : <Play size={16} />}开始全量采集</button>
        </form>
      </section>

      {result && <>
        {result.warnings.length > 0 && <div className="global-error"><AlertTriangle size={18} /><span>{result.warnings.join('；')}</span></div>}
        <section className="crawler-debug-summary">
          <div><strong>{result.sources.length}</strong><span>数据源</span></div>
          <div><strong>{result.evidence.length}</strong><span>结构化证据</span></div>
          <div><strong>{result.sources.reduce((total, item) => total + item.returned_count, 0)}</strong><span>来源返回</span></div>
          <div><strong>{result.warnings.length}</strong><span>告警</span></div>
          <div className="trace-id"><strong>Trace</strong><span>{result.trace_id}</span></div>
          {result.review_markdown_path && <div className="trace-id"><strong>审核 Markdown</strong><span>{result.review_markdown_path}</span></div>}
        </section>
        <section className="panel collection-review-panel">
          <div>
            <span className={`pill ${effectiveBatchStatus === 'failed' ? 'failed' : effectiveBatchStatus === 'completed' ? 'completed' : 'degraded'}`}>{batchStatusText}</span>
            <h2>知识库审核</h2>
            <p>本次采集已暂存。审核来源和正文后，再整批写入 RAG 知识库。</p>
            {!result.batch_id && <div className="collection-review-warning"><AlertTriangle size={14} />当前结果未生成审核批次，请执行暂存表迁移后重新采集。</div>}
          </div>
          <div className="collection-review-actions">
            {batchResult?.status === 'completed' && (
              <div className="collection-ingestion-stats">
                <span>原始 {batchResult.evidence_count}</span>
                <span>事件 {batchResult.curated_event_count}</span>
                <span>去重 {batchResult.duplicates_removed}</span>
                <span>跳过例行 {batchResult.routine_events_skipped}</span>
                <span>新增 {batchResult.documents_created}</span>
                <span>跳过重复 {batchResult.documents_skipped}</span>
                <span>分块 {batchResult.chunks_created}</span>
                <span>向量 {batchResult.embeddings_created}</span>
              </div>
            )}
            {effectiveBatchStatus === 'completed' ? (
              <button className="icon-text-button" type="button" onClick={() => { window.location.hash = '#/knowledge'; }}><Database size={16} />查看知识库</button>
            ) : (
              <button className="primary-button" type="button" disabled={!canIngest || Boolean(busy)} onClick={writeBatchToKnowledgeBase}>
                {busy === 'ingest' ? <Loader2 className="spin" size={16} /> : <Database size={16} />}
                {result.batch_id ? '写入知识库' : '未生成审核批次'}
              </button>
            )}
          </div>
        </section>
        <section className="source-debug-list">
          {result.sources.map((source) => <article className="panel source-debug-card" key={source.tool_name}>
            <div className="source-debug-heading">
              <div><h2>{source.source}</h2><p>{source.tool_name} · {source.description}</p></div>
              <span className={`pill ${source.status === 'failed' ? 'failed' : source.status === 'empty' ? 'degraded' : 'completed'}`}>{source.status === 'failed' ? '失败' : source.status === 'empty' ? '无结果' : `${source.returned_count} 条`}</span>
            </div>
            {source.error_message && <div className="source-error"><AlertTriangle size={15} />{source.error_code || 'source_error'}: {source.error_message}</div>}
            <div className="source-debug-stats">
              <span>原始 {source.raw_count ?? '-'}</span>
              <span>匹配 {source.matched_count ?? source.returned_count}</span>
              <span>过滤 {source.filtered_count ?? '-'}</span>
              <span>请求 {source.meta?.request_count ?? '-'} 页</span>
              <span>完整 {source.meta?.complete === false ? '否' : '是'}</span>
              {source.meta?.stop_reasons?.length > 0 && <span>停止：{source.meta.stop_reasons.join('、')}</span>}
              {source.filter_strategy && <span>规则：{source.filter_strategy}</span>}
            </div>
            <div className="source-debug-items">
              {source.items.map((item, index) => <article className="source-debug-item" key={`${source.tool_name}-${index}-${item.title}`}>
                <div className="source-debug-item-title"><strong>{item.title || '无标题'}</strong>{item.url && <a href={item.url} target="_blank" rel="noreferrer" title="打开原文"><ExternalLink size={14} /></a>}</div>
                <p>{item.text_preview || '无摘要'}</p>
                {item.stock_codes.length > 0 && <div className="assignment-tags">{item.stock_codes.map((code) => <span key={code}>{code}</span>)}</div>}
                <small>{item.source_type} · {formatDateTime(item.published_at) || '无发布时间'} · 相关 {formatPercent(item.relevance_score)} · 可信 {formatPercent(item.credibility_score)}</small>
              </article>)}
              {!source.items.length && <div className="empty-state">该数据源本次没有返回可用新闻。</div>}
            </div>
            {Object.keys(source.meta || {}).length > 0 && <details className="raw-meta"><summary>采集元数据</summary><pre>{JSON.stringify(source.meta, null, 2)}</pre></details>}
          </article>)}
        </section>
      </>}
      {!result && !busy && <div className="empty-state large crawler-debug-empty"><Search size={22} /><span>直接开始全量采集。本页面不会调用 DeepSeek，不消耗 LLM token。</span></div>}
    </main>
  );
}

function AuthPanel() {
  const [mode, setMode] = useState('signin');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [oauthBusy, setOauthBusy] = useState('');
  const [githubEnabled, setGithubEnabled] = useState(null);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  function useDefaultAdmin() {
    setMode('signin');
    setEmail(defaultAdminEmail);
    setPassword(defaultAdminPassword);
    setError('');
    setMessage('已填充默认管理员账号。');
  }

  async function createDefaultAdmin() {
    setBusy(true);
    setError('');
    setMessage('');
    const { data, error: signupError } = await supabase.auth.signUp({
      email: defaultAdminEmail,
      password: defaultAdminPassword,
    });
    if (signupError) {
      setError(signupError.message);
    } else if (data?.session) {
      setMessage('默认管理员已创建并登录。');
    } else {
      setMessage('默认管理员已创建，请在 Supabase Auth Users 中确认邮箱后登录。');
    }
    setBusy(false);
  }

  useEffect(() => {
    let mounted = true;
    async function loadAuthSettings() {
      try {
        const response = await fetch(`${supabaseUrl.replace(/\/$/, '')}/auth/v1/settings`, {
          headers: {
            apikey: supabaseAnonKey,
          },
        });
        if (!response.ok) throw new Error('Failed to load auth settings');
        const settings = await response.json();
        if (mounted) setGithubEnabled(Boolean(settings.external?.github));
      } catch {
        if (mounted) setGithubEnabled(null);
      }
    }
    loadAuthSettings();
    return () => {
      mounted = false;
    };
  }, []);

  async function handleSubmit(event) {
    event.preventDefault();
    setBusy(true);
    setError('');
    setMessage('');
    const action = mode === 'signup' ? supabase.auth.signUp : supabase.auth.signInWithPassword;
    const { error: authError } = await action.call(supabase.auth, { email, password });
    if (authError) {
      setError(authError.message);
    } else if (mode === 'signup') {
      setMessage('注册已提交，请按 Supabase Auth 设置完成确认。');
    }
    setBusy(false);
  }

  async function handleGithubLogin() {
    if (githubEnabled === false) {
      setError('Supabase 项目还没有启用 GitHub provider。');
      return;
    }
    setOauthBusy('github');
    setError('');
    setMessage('');
    const { error: oauthError } = await supabase.auth.signInWithOAuth({
      provider: 'github',
      options: {
        redirectTo: `${window.location.origin}/`,
      },
    });
    if (oauthError) {
      setError(oauthError.message);
      setOauthBusy('');
    }
  }

  async function handleMagicLinkLogin() {
    const normalizedEmail = email.trim();
    if (!normalizedEmail) {
      setError('请先输入邮箱。');
      return;
    }
    setOauthBusy('email');
    setError('');
    setMessage('');
    const { error: otpError } = await supabase.auth.signInWithOtp({
      email: normalizedEmail,
      options: {
        shouldCreateUser: true,
        emailRedirectTo: `${window.location.origin}/`,
      },
    });
    if (otpError) {
      setError(otpError.message);
    } else {
      setMessage('登录链接已发送，请打开邮箱点击链接完成登录。');
    }
    setOauthBusy('');
  }

  return (
    <main className="auth-shell">
      <section className="auth-panel">
        <div className="brand-row">
          <span className="brand-mark">MP</span>
          <div>
            <h1>盘前自选股工作台</h1>
            <p>Supabase Auth</p>
          </div>
        </div>

        <div className="segmented">
          <button className={mode === 'signin' ? 'active' : ''} onClick={() => setMode('signin')} type="button">
            登录
          </button>
          <button className={mode === 'signup' ? 'active' : ''} onClick={() => setMode('signup')} type="button">
            注册
          </button>
        </div>

        <form className="auth-form" onSubmit={handleSubmit}>
          <label>
            邮箱
            <input value={email} onChange={(event) => setEmail(event.target.value)} type="email" autoComplete="email" required />
          </label>
          <label>
            密码
            <input
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              type="password"
              autoComplete={mode === 'signin' ? 'current-password' : 'new-password'}
              minLength={6}
              required
            />
          </label>
          {error && <div className="notice error">{error}</div>}
          {message && <div className="notice success">{message}</div>}
          <button className="primary-button" disabled={busy} type="submit">
            {busy ? <Loader2 className="spin" size={16} /> : <ShieldCheck size={16} />}
            {mode === 'signin' ? '登录' : '创建账户'}
          </button>
        </form>

        <section className="default-admin-card">
          <div className="default-admin-heading">
            <div><strong>本地默认管理员</strong><small>仅适合开发环境</small></div>
            <ShieldCheck size={17} />
          </div>
          <dl>
            <div><dt>账号</dt><dd>{defaultAdminEmail}</dd></div>
            <div><dt>密码</dt><dd>{defaultAdminPassword}</dd></div>
          </dl>
          <div className="default-admin-actions">
            <button className="secondary-button" disabled={busy} onClick={useDefaultAdmin} type="button">填充登录</button>
            <button className="secondary-button" disabled={busy} onClick={createDefaultAdmin} type="button">创建账号</button>
          </div>
          <p>首次使用需在 Supabase Auth Users 中确认邮箱；生产环境请立即修改密码。</p>
        </section>

        <button className="magic-link-button" disabled={oauthBusy === 'email'} onClick={handleMagicLinkLogin} type="button">
          {oauthBusy === 'email' ? <Loader2 className="spin" size={16} /> : <Mail size={17} />}
          邮箱快捷登录
        </button>

        <div className="auth-divider">
          <span />
          <em>快速登录</em>
          <span />
        </div>

        <button className="oauth-button" disabled={oauthBusy === 'github' || githubEnabled === false} onClick={handleGithubLogin} type="button">
          {oauthBusy === 'github' ? <Loader2 className="spin" size={16} /> : <Github size={17} />}
          {githubEnabled === false ? 'GitHub 未启用' : 'GitHub 登录'}
        </button>
        {githubEnabled === false && <div className="notice subtle">在 Supabase Authentication Providers 中启用 GitHub 后刷新页面。</div>}
      </section>
    </main>
  );
}

function UserPortal({ session }) {
  const token = session.access_token;
  const [watchlist, setWatchlist] = useState([]);
  const [today, setToday] = useState(null);
  const [debugEvidence, setDebugEvidence] = useState([]);
  const [runDate, setRunDate] = useState(todayInShanghai());
  const [activeBriefId, setActiveBriefId] = useState('');
  const [detailMode, setDetailMode] = useState('brief');
  const [evidenceSearch, setEvidenceSearch] = useState('');
  const [activeEvidenceId, setActiveEvidenceId] = useState('');
  const [stockSearch, setStockSearch] = useState('');
  const [suggestions, setSuggestions] = useState([]);
  const [searchingStocks, setSearchingStocks] = useState(false);
  const [searchError, setSearchError] = useState('');
  const [notificationEnabled, setNotificationEnabled] = useState(false);
  const [webhookUrl, setWebhookUrl] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  const loadData = useCallback(async () => {
    setBusy('refresh');
    setError('');
    try {
      const [watchlistRows, todayData, debugRows] = await Promise.all([
        fetchWatchlist(token),
        fetchPremarketToday(token, runDate),
        fetchDebugEvidence({ limit: 500 }).catch(() => []),
      ]);
      setWatchlist(watchlistRows);
      setToday(todayData);
      setDebugEvidence(debugRows);
      if (todayData.notification_settings) {
        setNotificationEnabled(todayData.notification_settings.enabled);
        setWebhookUrl(todayData.notification_settings.webhook_url || '');
      }
      if (todayData.briefs?.length) {
        setActiveBriefId((current) => (todayData.briefs.some((item) => item.id === current) ? current : todayData.briefs[0].id));
      } else {
        setActiveBriefId('');
      }
    } catch (loadError) {
      setError(loadError.message);
    } finally {
      setBusy('');
    }
  }, [runDate, token]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  useEffect(() => {
    const query = stockSearch.trim();
    if (!query) {
      setSuggestions([]);
      setSearchError('');
      setSearchingStocks(false);
      return undefined;
    }
    let cancelled = false;
    const handle = window.setTimeout(async () => {
      setSearchingStocks(true);
      setSearchError('');
      try {
        const rows = await searchMarketStocks(query, 8);
        if (!cancelled) {
          setSuggestions(rows);
          setSearchError(rows.length ? '' : '没有找到匹配的股票');
        }
      } catch (error) {
        if (!cancelled) {
          setSuggestions([]);
          setSearchError(error.message || '搜索失败');
        }
      } finally {
        if (!cancelled) setSearchingStocks(false);
      }
    }, 180);
    return () => {
      cancelled = true;
      window.clearTimeout(handle);
    };
  }, [stockSearch]);

  const activeBrief = useMemo(() => {
    if (!today?.briefs?.length) return null;
    return today.briefs.find((item) => item.id === activeBriefId) || today.briefs[0];
  }, [activeBriefId, today]);

  const savedEvidenceRows = useMemo(() => {
    const rows = new Map();
    for (const brief of today?.briefs || []) {
      for (const [index, evidence] of (brief.evidence || []).entries()) {
        const id = evidence.id || `${brief.id}:${index}`;
        if (!rows.has(id)) {
          rows.set(id, {
            ...evidence,
            id,
            saved_in_brief: true,
            brief_stock_name: brief.stock_name,
            brief_stock_symbol: brief.stock_symbol,
          });
        }
      }
    }
    return Array.from(rows.values());
  }, [today]);

  const evidenceRows = useMemo(() => {
    const rows = new Map();
    for (const evidence of savedEvidenceRows) {
      rows.set(evidence.id, evidence);
    }
    for (const evidence of debugEvidence || []) {
      const id = evidence.id || evidence.hash || `${evidence.source}:${evidence.title}`;
      if (!rows.has(id)) {
        rows.set(id, { ...evidence, id, saved_in_brief: false });
      }
    }
    return Array.from(rows.values()).sort((left, right) => {
      const leftTime = new Date(left.published_at || left.fetched_at || 0).getTime();
      const rightTime = new Date(right.published_at || right.fetched_at || 0).getTime();
      return rightTime - leftTime;
    });
  }, [debugEvidence, savedEvidenceRows]);

  const filteredEvidenceRows = useMemo(() => {
    const keyword = evidenceSearch.trim().toLowerCase();
    if (!keyword) return evidenceRows;
    return evidenceRows.filter((item) => {
      const fields = [
        item.id,
        item.source,
        item.source_type,
        item.title,
        item.text,
        item.url,
        item.brief_stock_name,
        item.brief_stock_symbol,
        ...(item.stock_codes || []),
        ...(item.boards || []),
      ];
      return fields.some((value) => String(value || '').toLowerCase().includes(keyword));
    });
  }, [evidenceRows, evidenceSearch]);

  const activeEvidence = useMemo(() => {
    if (!filteredEvidenceRows.length) return null;
    return filteredEvidenceRows.find((item) => item.id === activeEvidenceId) || filteredEvidenceRows[0];
  }, [activeEvidenceId, filteredEvidenceRows]);

  useEffect(() => {
    setActiveEvidenceId((current) => (filteredEvidenceRows.some((item) => item.id === current) ? current : filteredEvidenceRows[0]?.id || ''));
  }, [filteredEvidenceRows]);

  async function addResolvedStock(stock) {
    if (!stock?.symbol) return;
    setBusy('add');
    setError('');
    try {
      await addWatchlistStock(token, {
        symbol: stock.symbol,
        name: stock.name || stock.symbol,
        aliases: stock.aliases || [],
        themes: stock.themes || [],
      });
      setStockSearch('');
      setSuggestions([]);
      setSearchError('');
      await loadData();
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy('');
    }
  }

  async function handleAdd(event) {
    event.preventDefault();
    const query = stockSearch.trim();
    if (!query) return;
    const directMatch = suggestions.find((stock) => [stock.symbol, stock.name, ...(stock.aliases || [])].some((item) => item?.toLowerCase() === query.toLowerCase()));
    const candidate = directMatch || suggestions[0];
    if (candidate) {
      await addResolvedStock(candidate);
      return;
    }

    setBusy('add');
    setError('');
    try {
      const rows = await searchMarketStocks(query, 1);
      if (!rows.length) {
        setError('没有找到匹配的股票');
        return;
      }
      await addResolvedStock(rows[0]);
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy('');
    }
  }

  async function handleDelete(itemId) {
    setBusy(`delete:${itemId}`);
    setError('');
    try {
      await deleteWatchlistStock(token, itemId);
      await loadData();
    } catch (deleteError) {
      setError(deleteError.message);
    } finally {
      setBusy('');
    }
  }

  async function handleRun() {
    setBusy('run');
    setError('');
    try {
      const nextToday = await runWatchlist(token, { trading_date: runDate, send_notifications: false });
      setToday(nextToday);
      setDebugEvidence(await fetchDebugEvidence({ limit: 500 }).catch(() => []));
      if (nextToday.briefs?.length) setActiveBriefId(nextToday.briefs[0].id);
    } catch (runError) {
      setError(runError.message);
    } finally {
      setBusy('');
    }
  }

  async function handleSaveNotification() {
    setBusy('notification');
    setError('');
    try {
      await updateNotificationSettings(token, {
        channel: 'feishu',
        enabled: notificationEnabled,
        webhook_url: webhookUrl || null,
      });
      await loadData();
    } catch (saveError) {
      setError(saveError.message);
    } finally {
      setBusy('');
    }
  }

  async function signOut() {
    await supabase.auth.signOut();
  }

  const latestRun = today?.latest_run;
  const briefCount = today?.briefs?.length || 0;
  const warningCount = latestRun?.warning_count || 0;
  const requestStatus = requestStatusText(busy, searchingStocks);

  return (
    <main className="app-shell" aria-busy={Boolean(requestStatus)}>
      <header className="topbar">
        <div className="brand-row">
          <span className="brand-mark">MP</span>
          <div>
            <h1>盘前自选股工作台</h1>
            <p>{session.user.email}</p>
          </div>
        </div>
        <div className="top-actions">
          <button className="icon-text-button" onClick={() => { window.location.hash = '#/playground'; }} type="button">
            <Terminal size={16} />
            Playground
          </button>
          <button className="icon-text-button" onClick={() => { window.location.hash = '#/knowledge'; }} type="button">
            <Database size={16} />
            知识库
          </button>
          <button className="icon-text-button" onClick={() => { window.location.hash = '#/crawler-debug'; }} type="button">
            <Activity size={16} />
            采集调试
          </button>
          <button className="icon-text-button" onClick={loadData} disabled={busy === 'refresh'} type="button">
            {busy === 'refresh' ? <Loader2 className="spin" size={16} /> : <RefreshCw size={16} />}
            刷新
          </button>
          <button className="icon-button" onClick={signOut} type="button" title="退出">
            <LogOut size={18} />
          </button>
        </div>
      </header>

      {requestStatus && (
        <div className="request-status" role="status" aria-live="polite">
          <Loader2 className="spin" size={16} />
          <span>{requestStatus}</span>
        </div>
      )}

      {error && (
        <div className="global-error">
          <AlertTriangle size={18} />
          <span>{error}</span>
        </div>
      )}

      <section className="workspace">
        <aside className="panel watchlist-panel">
          <div className="panel-heading">
            <div>
              <h2>自选股</h2>
              <p>{watchlist.length} 只</p>
            </div>
            <Search size={18} />
          </div>

          <form className="stock-form" onSubmit={handleAdd}>
            <label>
              搜索
              <div className="search-box">
                <Search size={16} />
                <input value={stockSearch} onChange={(event) => setStockSearch(event.target.value)} placeholder="输入股票名称或代码" />
              </div>
            </label>
            {suggestions.length > 0 && (
              <div className="suggestion-list">
                {suggestions.map((stock) => (
                  <button key={stock.symbol} onClick={() => addResolvedStock(stock)} disabled={busy === 'add'} type="button">
                    <span>
                      <strong>{stock.name}</strong>
                      <em>{stock.symbol}</em>
                      {stock.themes?.length > 0 && <small>{stock.themes.slice(0, 3).join('、')}</small>}
                    </span>
                    <Plus size={16} />
                  </button>
                ))}
              </div>
            )}
            {stockSearch.trim() && !suggestions.length && (searchingStocks || searchError) && (
              <div className={`search-hint ${searchError && !searchingStocks ? 'error' : ''}`}>
                {searchingStocks ? '正在搜索...' : searchError}
              </div>
            )}
            <button className="primary-button" disabled={busy === 'add'} type="submit">
              {busy === 'add' ? <Loader2 className="spin" size={16} /> : <Plus size={16} />}
              添加
            </button>
          </form>

          <div className="watchlist-list">
            {watchlist.map((item) => (
              <article className="stock-row" key={item.id}>
                <div>
                  <strong>{item.name}</strong>
                  <span>{item.symbol}</span>
                  {item.themes?.length > 0 && <small>{item.themes.slice(0, 3).join('、')}</small>}
                </div>
                <button className="icon-button danger" onClick={() => handleDelete(item.id)} disabled={busy === `delete:${item.id}`} type="button" title="删除">
                  {busy === `delete:${item.id}` ? <Loader2 className="spin" size={16} /> : <Trash2 size={16} />}
                </button>
              </article>
            ))}
            {watchlist.length === 0 && <div className="empty-state">暂无自选股</div>}
          </div>
        </aside>

        <section className="panel today-panel">
          <div className="panel-heading">
            <div>
              <h2>今日盘前</h2>
              <p>{runDate}</p>
            </div>
            <CalendarDays size={18} />
          </div>

          <div className="run-toolbar">
            <input value={runDate} onChange={(event) => setRunDate(event.target.value)} type="date" />
            <button className="primary-button" onClick={handleRun} disabled={busy === 'run' || watchlist.length === 0} type="button">
              {busy === 'run' ? <Loader2 className="spin" size={16} /> : <Play size={16} />}
              运行
            </button>
          </div>

          <div className="metric-grid">
            <Metric label="自选股" value={today?.watchlist_count ?? watchlist.length} />
            <Metric label="简报" value={briefCount} />
            <Metric label="告警" value={warningCount} tone={warningCount ? 'warning' : 'ok'} />
            <Metric label="状态" value={statusText(latestRun?.status)} tone={latestRun?.status || 'idle'} />
          </div>

          <div className="brief-list">
            {today?.briefs?.map((brief) => (
              <button
                className={`brief-row ${activeBrief?.id === brief.id ? 'active' : ''}`}
                key={brief.id}
                onClick={() => setActiveBriefId(brief.id)}
                type="button"
              >
                <span className={`status-dot ${brief.status}`} />
                <div>
                  <strong>{brief.stock_name}</strong>
                  <span>{brief.title}</span>
                </div>
              </button>
            ))}
            {!today?.briefs?.length && (
              <div className="empty-state large">
                <Newspaper size={22} />
                <span>暂无盘前简报</span>
              </div>
            )}
          </div>
        </section>

        <aside className="panel detail-panel">
          <div className="panel-heading">
            <div>
              <h2>{detailMode === 'brief' ? '简报' : '资料库'}</h2>
              <p>{detailMode === 'brief' ? activeBrief?.stock_symbol || '未选择' : `${filteredEvidenceRows.length} / ${evidenceRows.length} 条`}</p>
            </div>
            {detailMode === 'brief' ? <Newspaper size={18} /> : <Database size={18} />}
          </div>

          <div className="segmented detail-tabs">
            <button className={detailMode === 'brief' ? 'active' : ''} onClick={() => setDetailMode('brief')} type="button">
              <Newspaper size={15} />
              简报
            </button>
            <button className={detailMode === 'library' ? 'active' : ''} onClick={() => setDetailMode('library')} type="button">
              <Database size={15} />
              资料库
            </button>
          </div>

          {detailMode === 'brief' ? (
            activeBrief ? (
              <article className="brief-detail">
                <div className="detail-title">
                  <h3>{activeBrief.title}</h3>
                  <span className={`pill ${activeBrief.status}`}>{statusText(activeBrief.status)}</span>
                </div>
                <pre>{activeBrief.markdown}</pre>
              </article>
            ) : (
              <div className="empty-state large">请选择简报</div>
            )
          ) : (
            <EvidenceLibrary
              activeEvidence={activeEvidence}
              evidenceRows={filteredEvidenceRows}
              evidenceSearch={evidenceSearch}
              onPickEvidence={setActiveEvidenceId}
              onSearch={setEvidenceSearch}
            />
          )}

          <section className="settings-panel">
            <div className="panel-heading compact">
              <div>
                <h2>通知</h2>
                <p>Feishu</p>
              </div>
              <Bell size={18} />
            </div>
            <label className="toggle-row">
              <input checked={notificationEnabled} onChange={(event) => setNotificationEnabled(event.target.checked)} type="checkbox" />
              <span>启用</span>
            </label>
            <label>
              Webhook
              <input value={webhookUrl} onChange={(event) => setWebhookUrl(event.target.value)} placeholder="https://open.feishu.cn/..." />
            </label>
            <button className="icon-text-button" onClick={handleSaveNotification} disabled={busy === 'notification'} type="button">
              {busy === 'notification' ? <Loader2 className="spin" size={16} /> : <Check size={16} />}
              保存
            </button>
          </section>
        </aside>
      </section>
    </main>
  );
}

function Metric({ label, value, tone = 'idle' }) {
  return (
    <div className={`metric ${tone}`}>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function EvidenceLibrary({ activeEvidence, evidenceRows, evidenceSearch, onPickEvidence, onSearch }) {
  return (
    <section className="evidence-library">
      <label>
        搜索资料
        <div className="search-box">
          <Search size={16} />
          <input value={evidenceSearch} onChange={(event) => onSearch(event.target.value)} placeholder="标题、全文、来源、股票代码" />
        </div>
      </label>

      <div className="evidence-layout">
        <div className="evidence-list">
          {evidenceRows.map((item) => (
            <button className={`evidence-row ${activeEvidence?.id === item.id ? 'active' : ''}`} key={item.id} onClick={() => onPickEvidence(item.id)} type="button">
              <FileText size={16} />
              <span>
                <strong>{item.title || item.id}</strong>
                <em>
                  {item.source || '未知来源'} · {item.source_type || 'unknown'} · {item.brief_stock_name || (item.stock_codes || []).join(',') || '未关联股票'}
                </em>
              </span>
            </button>
          ))}
          {!evidenceRows.length && <div className="empty-state">暂无资料</div>}
        </div>

        {activeEvidence ? (
          <article className="evidence-detail">
            <div className="detail-title">
              <h3>{activeEvidence.title || activeEvidence.id}</h3>
              <span className="pill neutral">{activeEvidence.saved_in_brief ? '已保存' : '缓存'}</span>
            </div>
            <dl className="evidence-meta">
              <div>
                <dt>ID</dt>
                <dd>{activeEvidence.id}</dd>
              </div>
              <div>
                <dt>来源</dt>
                <dd>{activeEvidence.source || '-'}</dd>
              </div>
              <div>
                <dt>类型</dt>
                <dd>{activeEvidence.source_type || '-'}</dd>
              </div>
              <div>
                <dt>股票</dt>
                <dd>{activeEvidence.brief_stock_symbol || (activeEvidence.stock_codes || []).join('、') || '-'}</dd>
              </div>
              <div>
                <dt>发布时间</dt>
                <dd>{formatDateTime(activeEvidence.published_at || activeEvidence.fetched_at)}</dd>
              </div>
              <div>
                <dt>评分</dt>
                <dd>
                  可信 {formatScore(activeEvidence.credibility_score)} / 相关 {formatScore(activeEvidence.relevance_score)}
                </dd>
              </div>
            </dl>
            {activeEvidence.url && (
              <a className="source-link" href={activeEvidence.url} target="_blank" rel="noreferrer">
                <ExternalLink size={15} />
                打开原文
              </a>
            )}
            <pre>{activeEvidence.text || '无正文'}</pre>
            {activeEvidence.raw_meta && (
              <details className="raw-meta">
                <summary>原始 metadata</summary>
                <pre>{JSON.stringify(activeEvidence.raw_meta, null, 2)}</pre>
              </details>
            )}
          </article>
        ) : (
          <div className="empty-state large">请选择资料</div>
        )}
      </div>
    </section>
  );
}

function formatScore(value) {
  if (typeof value !== 'number') return '-';
  return value.toFixed(2);
}

function formatDateTime(value) {
  if (!value) return '-';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString('zh-CN', { hour12: false });
}

createRoot(document.getElementById('root')).render(<App />);
