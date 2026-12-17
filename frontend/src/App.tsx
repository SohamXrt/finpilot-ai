import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import {
  Activity, AlertTriangle, ArrowDownRight, ArrowUpRight, BarChart3, Bell, Bot, BrainCircuit,
  CheckCircle2, ChevronDown, CircleDollarSign, Clock3, Download, FileSpreadsheet, Gauge,
  LayoutDashboard, Link2, Loader2, Menu, MessageSquareText, RefreshCw, Search, ShieldAlert,
  Sparkles, Wallet, X, Zap,
} from 'lucide-react'
import {
  Area, AreaChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip,
  XAxis, YAxis,
} from 'recharts'

const API = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'
type AnyRow = Record<string, any>
type Page = 'Overview' | 'Transactions' | 'Reconciliation' | 'Cash flow' | 'Risk monitor' | 'AI copilot' | 'Reports' | 'Integrations'

async function api<T = any>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, init)
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}))
    throw new Error(payload.detail || `Request failed (${response.status})`)
  }
  return response.json()
}
const money = (value: number) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(value || 0)
const exactMoney = (value: number) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 }).format(value || 0)
const shortDate = (value: string) => new Date(value).toLocaleDateString('en-IN', { day: '2-digit', month: 'short' })

const navItems: { name: Page; icon: any; group: string }[] = [
  { name: 'Overview', icon: LayoutDashboard, group: 'Workspace' },
  { name: 'Transactions', icon: Activity, group: 'Workspace' },
  { name: 'Reconciliation', icon: FileSpreadsheet, group: 'Workspace' },
  { name: 'Cash flow', icon: Wallet, group: 'Intelligence' },
  { name: 'Risk monitor', icon: ShieldAlert, group: 'Intelligence' },
  { name: 'AI copilot', icon: Bot, group: 'Intelligence' },
  { name: 'Reports', icon: BarChart3, group: 'Manage' },
  { name: 'Integrations', icon: Link2, group: 'Manage' },
]

function App() {
  const [page, setPage] = useState<Page>('Overview')
  const [mobileNav, setMobileNav] = useState(false)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [summary, setSummary] = useState<AnyRow | null>(null)
  const [analytics, setAnalytics] = useState<AnyRow | null>(null)
  const [transactions, setTransactions] = useState<AnyRow[]>([])
  const [reconciliation, setReconciliation] = useState<AnyRow[]>([])
  const [batchReport, setBatchReport] = useState<AnyRow | null>(null)
  const [investigation, setInvestigation] = useState<AnyRow | null>(null)
  const [forecast, setForecast] = useState<AnyRow | null>(null)
  const [anomalies, setAnomalies] = useState<AnyRow[]>([])
  const [insights, setInsights] = useState<AnyRow[]>([])
  const [razorpay, setRazorpay] = useState<AnyRow | null>(null)
  const [chatInput, setChatInput] = useState('')
  const [chatBusy, setChatBusy] = useState(false)
  const [messages, setMessages] = useState<{ role: 'assistant' | 'user'; text: string; refs?: string[] }[]>([
    { role: 'assistant', text: 'Hi, I’m FinPilot. I can investigate your financial data, explain reconciliation gaps, review anomalies and estimate future net cash movement. What would you like to understand?' },
  ])
  const [searchTerm, setSearchTerm] = useState('')

  const loadData = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const [s, a, t, r, f, an, ins, rz, b] = await Promise.all([
        api('/api/dashboard/summary'), api('/api/dashboard/analytics'), api('/api/transactions?limit=100'),
        api('/api/reconciliation/results'), api('/api/cashflow/forecast?days=30'), api('/api/anomalies'),
        api('/api/insights'), api('/api/integrations/razorpay/status'), api('/api/reconciliation/batches/latest'),
      ])
      setSummary(s); setAnalytics(a); setTransactions(t.items); setReconciliation(r.items); setForecast(f)
      setAnomalies(an.items); setInsights(ins.items); setRazorpay(rz); setBatchReport(b)
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not load data. Is the backend running?') }
    finally { setLoading(false) }
  }, [])
  useEffect(() => { void loadData() }, [loadData])

  const runAction = async (label: string, path: string, method = 'POST') => {
    setBusy(label); setError('')
    try { await api(path, { method }); await loadData() }
    catch (e) { setError(e instanceof Error ? e.message : 'Action failed') }
    finally { setBusy('') }
  }
  const sendChat = async (event?: FormEvent) => {
    event?.preventDefault()
    const text = chatInput.trim()
    if (!text || chatBusy) return
    setMessages(prev => [...prev, { role: 'user', text }]); setChatInput(''); setChatBusy(true)
    try {
      const result = await api('/api/ai/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ message: text }) })
      setMessages(prev => [...prev, { role: 'assistant', text: result.answer, refs: result.references }])
    } catch (e) { setMessages(prev => [...prev, { role: 'assistant', text: e instanceof Error ? e.message : 'The assistant could not respond.' }]) }
    finally { setChatBusy(false) }
  }
  const investigatePayment = async (paymentId: string) => {
    setBusy(`Investigating ${paymentId}`); setError(''); setInvestigation(null)
    try { setInvestigation(await api(`/api/reconciliation/items/${encodeURIComponent(paymentId)}/investigate`, { method: 'POST' })) }
    catch (e) { setError(e instanceof Error ? e.message : 'Investigation failed') }
    finally { setBusy('') }
  }
  const uploadReconciliationSource = async (kind: string, file?: File) => {
    if (!file) return
    setBusy(`Importing ${kind}`); setError('')
    try { const data = new FormData(); data.append('file', file); await api(`/api/imports/${kind}.csv`, { method: 'POST', body: data }); await loadData() }
    catch (e) { setError(e instanceof Error ? e.message : `Could not import ${kind}`) }
    finally { setBusy('') }
  }
  const reviewPayment = async (paymentId: string, decision: string, batchId: string) => {
    setBusy(`Saving review ${paymentId}`); setError('')
    try { await api(`/api/reconciliation/batches/${batchId}/items/${encodeURIComponent(paymentId)}/review`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ decision, note: 'Reviewed in FinPilot dashboard.' }) }); await loadData() }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not save review') }
    finally { setBusy('') }
  }
  const uploadCsv = async (file?: File) => {
    if (!file) return
    setBusy('Importing CSV'); setError('')
    try { const data = new FormData(); data.append('file', file); await api('/api/imports/transactions.csv', { method: 'POST', body: data }); await loadData() }
    catch (e) { setError(e instanceof Error ? e.message : 'CSV import failed') }
    finally { setBusy('') }
  }
  const filteredTransactions = useMemo(() => transactions.filter(t => [t.id, t.customer, t.order_id, t.status].filter(Boolean).join(' ').toLowerCase().includes(searchTerm.toLowerCase())), [transactions, searchTerm])

  return <div className="app-shell">
    <aside className={`sidebar ${mobileNav ? 'sidebar-open' : ''}`}>
      <div className="brand"><div className="brand-mark"><BrainCircuit size={21}/></div><div><strong>finpilot<span>.</span></strong><small>FINANCE INTELLIGENCE</small></div><button className="mobile-close" onClick={() => setMobileNav(false)}><X size={18}/></button></div>
      <div className="workspace-switch"><div className="workspace-avatar">N</div><div className="workspace-copy"><strong>Northstar Goods</strong><span>Business workspace</span></div><ChevronDown size={15}/></div>
      <nav className="nav-list">{['Workspace', 'Intelligence', 'Manage'].map(group => <div className="nav-group" key={group}><p>{group}</p>{navItems.filter(item => item.group === group).map(item => { const Icon = item.icon; return <button key={item.name} className={`nav-link ${page === item.name ? 'active' : ''}`} onClick={() => { setPage(item.name); setMobileNav(false) }}><Icon size={17}/><span>{item.name}</span>{item.name === 'Reconciliation' && (summary?.unreconciled_count ?? 0) > 0 && <b className="nav-count">{summary?.unreconciled_count ?? 0}</b>}</button> })}</div>)}</nav>
      <div className="sidebar-bottom"><div className="plan-card"><div className="plan-icon"><Sparkles size={16}/></div><strong>Finance, on autopilot.</strong><p>Turn scattered transactions into your next best decision.</p><button onClick={() => setPage('AI copilot')}>Talk to FinPilot <ArrowUpRight size={14}/></button></div><div className="profile-row"><div className="profile-avatar">S</div><div><strong>Soham</strong><span>Owner account</span></div><ChevronDown size={14}/></div></div>
    </aside>
    {mobileNav && <button className="mobile-overlay" aria-label="Close menu" onClick={() => setMobileNav(false)} />}
    <main className="main-area">
      <header className="topbar"><div className="topbar-left"><button className="mobile-menu" onClick={() => setMobileNav(true)}><Menu size={20}/></button><div className="breadcrumb">Northstar Goods <span>/</span> <strong>{page}</strong></div></div><div className="topbar-actions"><div className="live-badge"><span/> Demo environment</div><button className="icon-button" title="Refresh data" onClick={() => void loadData()}><RefreshCw size={17}/></button><button className="icon-button notification" title="Notifications"><Bell size={17}/><i/></button><div className="top-avatar">S</div></div></header>
      <div className="page-content">
        {error && <div className="alert-banner error-banner"><AlertTriangle size={17}/><span>{error}</span><button onClick={() => setError('')}><X size={15}/></button></div>}
        {loading ? <div className="loading-state"><Loader2 className="spin" size={26}/><span>Loading your financial workspace…</span></div> : <>
          {page === 'Overview' && <Overview summary={summary} analytics={analytics} insights={insights} anomalies={anomalies} onNavigate={setPage} onReset={() => runAction('Resetting demo', '/api/demo/reset') } busy={busy}/>}
          {page === 'Transactions' && <Transactions rows={filteredTransactions} searchTerm={searchTerm} onSearch={setSearchTerm} onUpload={uploadCsv} busy={busy}/>}
          {page === 'Reconciliation' && <Reconciliation rows={batchReport?.items?.length ? batchReport.items : reconciliation} batch={batchReport?.batch} investigation={investigation} onInvestigate={investigatePayment} onReview={reviewPayment} onUploadSource={uploadReconciliationSource} onRun={() => { setInvestigation(null); return runAction('Running reconciliation', '/api/reconciliation/run') }} busy={busy}/>}
          {page === 'Cash flow' && <CashFlow forecast={forecast} />}
          {page === 'Risk monitor' && <RiskMonitor rows={anomalies}/>}
          {page === 'AI copilot' && <Copilot messages={messages} input={chatInput} setInput={setChatInput} busy={chatBusy} onSend={sendChat}/>}
          {page === 'Reports' && <Reports summary={summary} onReset={() => runAction('Resetting demo', '/api/demo/reset')} busy={busy}/>}
          {page === 'Integrations' && <Integrations razorpay={razorpay} busy={busy} onSync={() => runAction('Syncing Razorpay', '/api/integrations/razorpay/sync')} onRefresh={loadData}/>}
        </>}
        <footer className="footer"><span>© 2026 FinPilot AI</span><span>Financial intelligence with evidence, not guesswork.</span><span className="footer-status"><i/> Systems operational</span></footer>
      </div>
    </main>
  </div>
}

function PageHeading({ eyebrow, title, subtitle, right }: { eyebrow: string; title: string; subtitle: string; right?: ReactNode }) {
  return <div className="page-heading"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{subtitle}</p></div>{right && <div className="heading-actions">{right}</div>}</div>
}
function Button({ children, onClick, secondary = false, disabled = false }: any) { return <button className={`button ${secondary ? 'button-secondary' : 'button-primary'}`} onClick={onClick} disabled={disabled}>{children}</button> }
function MetricCard({ label, value, note, icon: Icon, tone = 'blue', trend }: any) { return <div className="metric-card"><div className="metric-top"><span>{label}</span><div className={`metric-icon ${tone}`}><Icon size={17}/></div></div><strong className="metric-value">{value}</strong><div className="metric-note">{trend && <span className={`trend ${trend > 0 ? 'positive' : 'negative'}`}>{trend > 0 ? <ArrowUpRight size={13}/> : <ArrowDownRight size={13}/>} {Math.abs(trend)}%</span>}<span>{note}</span></div></div> }
function Panel({ title, subtitle, action, children, className = '' }: any) { return <section className={`panel ${className}`}><div className="panel-heading"><div><h3>{title}</h3>{subtitle && <p>{subtitle}</p>}</div>{action}</div>{children}</section> }
function StatusPill({ status }: { status: string }) { const cls = status.toLowerCase().replaceAll('_', '-'); return <span className={`status-pill ${cls}`}>{status.replaceAll('_', ' ')}</span> }

function Overview({ summary, analytics, insights, anomalies, onNavigate, onReset, busy }: any) {
  const data = analytics?.revenue_by_month || []
  return <>
    <PageHeading eyebrow={`${new Date().toLocaleDateString('en-IN', { weekday: 'long', month: 'long', day: 'numeric' }).toUpperCase()} · BUSINESS OVERVIEW`} title="Good afternoon, Soham" subtitle="Here’s the financial pulse of Northstar Goods. Your numbers, patterns and next moves — in one place." right={<><Button secondary onClick={onReset} disabled={!!busy}><RefreshCw size={15}/> Reset demo data</Button><Button onClick={() => onNavigate('AI copilot')}><Sparkles size={15}/> Ask FinPilot</Button></>}/>
    <div className="data-notice"><div className="notice-icon"><Zap size={15}/></div><span><strong>Demo data is active.</strong> These are synthetic transactions for the hackathon prototype, not live Razorpay or bank records.</span><button onClick={() => onNavigate('Integrations')}>Connect data <ArrowUpRight size={13}/></button></div>
    <div className="metrics-grid">
      <MetricCard label="Captured payment value" value={money(summary?.captured_revenue)} note={`${summary?.captured_count || 0} successful payments`} icon={CircleDollarSign} tone="blue"/>
      <MetricCard label="Net settlements recorded" value={money(summary?.net_settlements)} note="Gateway settlement records" icon={Wallet} tone="green"/>
      <MetricCard label="Needs reconciliation" value={summary?.unreconciled_count ?? '—'} note={`${money(summary?.unreconciled_amount)} discrepancy / pending`} icon={FileSpreadsheet} tone="amber"/>
      <MetricCard label="Payment failure rate" value={`${summary?.failure_rate ?? 0}%`} note={`${summary?.failed_count || 0} failed attempts`} icon={Activity} tone="rose"/>
    </div>
    <div className="content-grid overview-grid">
      <Panel title="Revenue performance" subtitle="Captured payment value by month" action={<span className="panel-chip">Last 90 days</span>} className="chart-panel"><div className="chart-legend"><span><i className="legend-dot blue-dot"/> Captured payments</span></div><div className="chart-wrap"><ResponsiveContainer width="100%" height="100%"><AreaChart data={data} margin={{ top: 10, right: 8, left: -18, bottom: 0 }}><defs><linearGradient id="revenueFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#4779ee" stopOpacity={0.22}/><stop offset="95%" stopColor="#4779ee" stopOpacity={0}/></linearGradient></defs><CartesianGrid strokeDasharray="3 5" vertical={false} stroke="#edf0f5"/><XAxis dataKey="period" tickLine={false} axisLine={false} tick={{ fill: '#929baa', fontSize: 11 }}/><YAxis tickLine={false} axisLine={false} tick={{ fill: '#929baa', fontSize: 11 }} tickFormatter={(v) => `₹${Math.round(v/1000)}k`}/><Tooltip formatter={(v: any) => exactMoney(Number(v))} contentStyle={{ border: '1px solid #e8ebf1', borderRadius: 12, boxShadow: '0 8px 24px rgba(24,39,75,.08)' }}/><Area type="monotone" dataKey="revenue" stroke="#4779ee" strokeWidth={2.5} fill="url(#revenueFill)" activeDot={{ r: 5, strokeWidth: 0 }}/></AreaChart></ResponsiveContainer></div></Panel>
      <Panel title="Payment health" subtitle="Status distribution across attempts" className="health-panel"><div className="health-chart"><ResponsiveContainer width="100%" height="100%"><PieChart><Pie data={analytics?.payment_status || []} dataKey="count" nameKey="status" innerRadius={61} outerRadius={83} paddingAngle={4} stroke="none">{(analytics?.payment_status || []).map((item: AnyRow, i: number) => <Cell key={item.status} fill={['#24a47b', '#ec6d73', '#e9b24e'][i] || '#b8c1d1'}/>)}</Pie><Tooltip/></PieChart></ResponsiveContainer><div className="donut-center"><strong>{summary?.captured_count || 0}</strong><span>captured</span></div></div><div className="health-legend">{(analytics?.payment_status || []).map((item: AnyRow, i: number) => <div key={item.status}><span><i style={{ background: ['#24a47b', '#ec6d73', '#e9b24e'][i] }}/>{item.status}</span><strong>{item.count}</strong></div>)}</div></Panel>
    </div>
    <div className="content-grid lower-grid">
      <Panel title="Priority insights" subtitle="Signals worth your attention" action={<button className="text-action" onClick={() => onNavigate('Risk monitor')}>View risk monitor <ArrowUpRight size={13}/></button>}><div className="insight-list">{(insights || []).slice(0, 3).map((item: AnyRow, i: number) => <div className="insight-row" key={i}><div className={`insight-symbol ${item.severity}`}><AlertTriangle size={16}/></div><div className="insight-copy"><div className="insight-title-line"><strong>{item.title}</strong><StatusPill status={item.severity}/></div><p>{item.description}</p><small>Evidence: {item.evidence}</small></div></div>)}</div></Panel>
      <Panel title="Anomaly watch" subtitle="Transactions flagged for review" action={<button className="text-action" onClick={() => onNavigate('Risk monitor')}>See all <ArrowUpRight size={13}/></button>}><div className="mini-anomaly-list">{(anomalies || []).slice(0, 4).map((item: AnyRow) => <div className="mini-anomaly" key={item.id}><div className="anomaly-dot"><ShieldAlert size={15}/></div><div><strong>{item.payment_id}</strong><span>{item.reason}</span></div><StatusPill status={item.risk_level}/></div>)}{!anomalies?.length && <div className="empty-small">No anomalies flagged by current rules.</div>}</div></Panel>
    </div>
  </>
}

function Transactions({ rows, searchTerm, onSearch, onUpload, busy }: any) {
  return <><PageHeading eyebrow="PAYMENT LEDGER" title="Transactions" subtitle="A searchable record of payment activity across your connected and imported sources." right={<><label className="button button-secondary upload-button"><Download size={15}/> Import CSV<input type="file" accept=".csv" onChange={(e) => onUpload(e.target.files?.[0])}/></label><a className="button button-primary" href={`${API}/api/transactions/template.csv`}><Download size={15}/> CSV template</a></>}/>
    <Panel title="Payment ledger" subtitle={`${rows.length} records loaded`}><div className="table-tools"><div className="search-box"><Search size={15}/><input value={searchTerm} onChange={e => onSearch(e.target.value)} placeholder="Search payment, order or customer…"/></div><span className="panel-chip">Latest first</span></div><div className="table-scroll"><table><thead><tr><th>Payment / Customer</th><th>Amount</th><th>Method</th><th>Status</th><th>Source</th><th>Date</th></tr></thead><tbody>{rows.map((row: AnyRow) => <tr key={row.id}><td><strong className="mono">{row.id}</strong><span className="sub-cell">{row.customer}</span></td><td className="amount-cell">{exactMoney(row.amount)}</td><td><span className="method-cell">{row.method}</span></td><td><StatusPill status={row.status}/></td><td><span className={`source-tag ${row.source}`}>{row.source}</span></td><td>{shortDate(row.created_at)}</td></tr>)}</tbody></table>{!rows.length && <div className="empty-state">No transactions match that search.</div>}</div></Panel>
    <div className="footnote"><CheckCircle2 size={14}/> Amounts are stored in paise and formatted as INR for display. Customer fields are redacted or illustrative in demo mode.</div>
  </>
}

function Reconciliation({ rows, batch, investigation, onInvestigate, onReview, onUploadSource, onRun, busy }: any) {
  const needsReview = rows.filter((r: AnyRow) => !['matched', 'not_captured'].includes(r.status))
  const tableRows = [...rows].sort((a: AnyRow, b: AnyRow) => Number(['matched', 'not_captured'].includes(a.status)) - Number(['matched', 'not_captured'].includes(b.status)))
  const accuracyLabel = batch?.measured_accuracy_pct == null ? 'Not measurable' : `${batch.measured_accuracy_pct}%`
  const precisionLabel = batch?.matched_precision_pct == null ? 'Not measurable' : `${batch.matched_precision_pct}%`
  return <>
    <PageHeading eyebrow="AUTONOMOUS FINANCE OPERATIONS" title="Reconciliation close" subtitle="Run a multi-source close across payments, orders, settlements and bank credits. FinPilot matches only when the available evidence is sufficient." right={<><Button secondary onClick={() => batch?.id && window.open(`${API}/api/reconciliation/batches/${batch.id}/report.csv`, '_blank')} disabled={!batch?.id}><Download size={15}/> Close report</Button><Button onClick={onRun} disabled={!!busy}><RefreshCw size={15} className={busy ? 'spin' : ''}/> {busy || 'Run batch close'}</Button></>}/>
    <div className="data-notice"><div className="notice-icon"><ShieldAlert size={15}/></div><span><strong>{batch?.evaluation_mode?.startsWith('ground_truth') ? 'Ground-truth evaluation mode.' : 'Evidence-first mode.'}</strong> The matcher is deterministic. Benchmark accuracy is measured only when hidden labels are available; imported/live records do not receive invented accuracy scores.</span></div>
    <Panel title="Import source ledgers" subtitle="Upload the independent files that form a finance close. FinPilot keeps source records separate and reconciles them using references, amounts and dates.">
      <div className="recon-import-grid">
        <div><strong>Orders ledger</strong><span>order_id · amount_paise</span><label className="button button-secondary upload-button"><Download size={14}/> Import orders<input type="file" accept=".csv" onChange={e => onUploadSource('orders', e.target.files?.[0])}/></label><a href={`${API}/api/reconciliation/templates/orders.csv`}>Download template</a></div>
        <div><strong>Settlement report</strong><span>settlement_id · payment_id · amount_paise</span><label className="button button-secondary upload-button"><Download size={14}/> Import settlements<input type="file" accept=".csv" onChange={e => onUploadSource('settlements', e.target.files?.[0])}/></label><a href={`${API}/api/reconciliation/templates/settlements.csv`}>Download template</a></div>
        <div><strong>Bank statement credits</strong><span>bank_transaction_id · amount_paise · UTR</span><label className="button button-secondary upload-button"><Download size={14}/> Import bank CSV<input type="file" accept=".csv" onChange={e => onUploadSource('bank-statement', e.target.files?.[0])}/></label><a href={`${API}/api/reconciliation/templates/bank-statement.csv`}>Download template</a></div>
      </div>
    </Panel>
    {batch ? <>
      <div className="recon-batch-header"><div><strong>Latest batch · {batch.dataset_source === 'demo' ? 'Synthetic benchmark' : batch.dataset_source}</strong><span>{new Date(batch.created_at).toLocaleString('en-IN')} · {batch.evaluation_mode.replaceAll('_', ' ')}</span></div><span className="panel-chip">{batch.records_processed.toLocaleString('en-IN')} source records processed</span></div>
      <div className="metrics-grid recon-metrics">
        <MetricCard label="Eligible payments" value={batch.eligible_records} note={`${batch.excluded_count} non-captured excluded`} icon={FileSpreadsheet} tone="blue"/>
        <MetricCard label="Match rate" value={`${batch.match_rate_pct}%`} note={`${batch.matched_count} auto-matched`} icon={CheckCircle2} tone="green"/>
        <MetricCard label="Measured accuracy" value={accuracyLabel} note={`${batch.ground_truth_count} labelled records`} icon={Gauge} tone="blue"/>
        <MetricCard label="Matched precision" value={precisionLabel} note={`${batch.false_matches} false matches`} icon={ShieldAlert} tone="amber"/>
      </div>
      <div className="recon-throughput"><span><strong>{batch.throughput_records_per_sec.toLocaleString('en-IN')}</strong> records/sec</span><span><strong>{batch.processing_ms.toFixed(2)} ms</strong> processing time</span><span><strong>{batch.exception_count}</strong> exceptions raised</span></div>
    </> : <div className="empty-state recon-empty"><FileSpreadsheet size={22}/><strong>No reconciliation batch has been run yet.</strong><span>Run the batch close to calculate match rate, measured accuracy, throughput and unresolved exceptions.</span></div>}
    {investigation && <Panel title={`Investigation · ${investigation.payment_id}`} subtitle={`${investigation.mode} · ${investigation.decision}`}><div className="investigation-body"><strong>{investigation.finding}</strong><p>{investigation.ai_explanation || investigation.recommended_next_step}</p><pre>{JSON.stringify(investigation.evidence, null, 2)}</pre></div></Panel>}
    <Panel title="Exception and match ledger" subtitle={`${needsReview.length} unresolved row(s). Every decision includes a method, confidence and explanation; uncertain records are never force-matched.`}>
      <div className="table-scroll"><table><thead><tr><th>Payment / source</th><th>Payment</th><th>Order</th><th>Settlement</th><th>Bank credit</th><th>Decision</th><th>Review</th><th>Action</th></tr></thead><tbody>{tableRows.slice(0, 250).map((r: AnyRow, i: number) => <tr key={r.payment_id || r.bank_transaction_id || i}><td><strong className="mono">{r.payment_id || r.bank_transaction_id}</strong><span className="sub-cell">{r.customer}</span><span className="sub-cell">{r.explanation}</span></td><td>{r.amount == null ? '—' : exactMoney(r.amount)}</td><td>{r.order_amount == null ? '—' : exactMoney(r.order_amount)}</td><td>{r.settlement_amount == null ? '—' : exactMoney(r.settlement_amount)}</td><td>{r.bank_amount == null ? '—' : exactMoney(r.bank_amount)}</td><td><StatusPill status={r.status}/><span className="sub-cell">{r.match_method} · {Math.round((r.confidence || 0) * 100)}%</span></td><td><StatusPill status={r.review_status || 'pending'}/></td><td>{r.payment_id && r.status !== 'not_captured' ? <div className="recon-actions"><button className="text-action" onClick={() => onInvestigate(r.payment_id)} disabled={!!busy}>Investigate</button>{r.review_status === 'pending' && <button className="text-action" onClick={() => batch?.id && onReview(r.payment_id, r.status === 'matched' ? 'approved_match' : 'confirmed_exception', batch.id)} disabled={!batch?.id || !!busy}>Mark reviewed</button>}</div> : '—'}</td></tr>)}</tbody></table>{!rows.length && <div className="empty-state">Run a batch to populate the ledger.</div>}</div>
    </Panel>
    <div className="footnote"><AlertTriangle size={14}/> Match rate is matched eligible payments divided by captured eligible payments. Accuracy and precision are reported only for seeded records with known ground truth; a live/imported batch reports these as not measurable.</div>
  </>
}

function CashFlow({ forecast }: any) {
  return <><PageHeading eyebrow="PREDICTIVE FINANCE" title="Cash-flow outlook" subtitle="A transparent estimate based on recent recorded settlements and expenses." right={<span className="panel-chip">30-day projection</span>}/>
    <div className="data-notice"><div className="notice-icon"><Gauge size={15}/></div><span><strong>Net movement estimate, not account balance.</strong> Opening cash, unrecorded expenses and uncertain future receipts are not available in this prototype.</span></div>
    <div className="metrics-grid three-metrics"><MetricCard label="30-day historical net movement" value={money(forecast?.historical_30d_net_movement)} note="Recorded settlements less expenses" icon={Wallet} tone="blue"/><MetricCard label="Average daily net movement" value={money(forecast?.average_daily_net_movement)} note="Based on the last 30 days" icon={Activity} tone="green"/><MetricCard label="Projected 30-day movement" value={money(forecast?.projected_net_movement)} note={`Confidence: ${forecast?.confidence || '—'}`} icon={BarChart3} tone="amber"/></div>
    <Panel title="Projected net movement" subtitle={forecast?.method}><div className="chart-wrap tall-chart"><ResponsiveContainer width="100%" height="100%"><AreaChart data={forecast?.forecast || []} margin={{ top: 12, right: 12, left: -15, bottom: 0 }}><defs><linearGradient id="cashFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#24a47b" stopOpacity={0.18}/><stop offset="100%" stopColor="#24a47b" stopOpacity={0}/></linearGradient></defs><CartesianGrid strokeDasharray="3 5" vertical={false} stroke="#edf0f5"/><XAxis dataKey="day" tickFormatter={v => v.slice(5)} tickLine={false} axisLine={false} tick={{ fill: '#929baa', fontSize: 11 }}/><YAxis tickFormatter={v => `₹${Math.round(v/1000)}k`} tickLine={false} axisLine={false} tick={{ fill: '#929baa', fontSize: 11 }}/><Tooltip formatter={(v: any) => exactMoney(Number(v))}/><Area type="monotone" dataKey="cumulative_predicted_movement" name="Cumulative predicted movement" stroke="#24a47b" strokeWidth={2.5} fill="url(#cashFill)"/></AreaChart></ResponsiveContainer></div></Panel>
    <div className="forecast-note"><Clock3 size={16}/><div><strong>How this estimate works</strong><p>{forecast?.warning}</p></div></div>
  </>
}

function RiskMonitor({ rows }: any) {
  const critical = rows.filter((r: AnyRow) => ['critical', 'high'].includes(r.risk_level)).length
  return <><PageHeading eyebrow="TRANSACTION MONITORING" title="Risk monitor" subtitle="Unusual activity surfaced by configurable rules. These are investigation signals, not fraud verdicts." right={<span className="panel-chip">{critical} high-priority signals</span>}/>
    <div className="metrics-grid three-metrics"><MetricCard label="Signals detected" value={rows.length} note="Current ruleset" icon={ShieldAlert} tone="amber"/><MetricCard label="High / critical" value={critical} note="Prioritise review" icon={AlertTriangle} tone="rose"/><MetricCard label="Detection approach" value="Rules + ML-ready" note="Interpretable baseline" icon={BrainCircuit} tone="blue"/></div>
    <Panel title="Flagged activity" subtitle="Open a transaction in the payment ledger to inspect its full history."><div className="risk-list">{rows.map((row: AnyRow) => <div className="risk-row" key={row.id}><div className={`risk-level-mark ${row.risk_level}`}/><div className="risk-main"><div className="risk-topline"><strong>{row.payment_id}</strong><StatusPill status={row.risk_level}/></div><p>{row.reason}</p><span>{row.customer} · {exactMoney(row.amount)} · {shortDate(row.created_at)}</span><small>Suggested review: {row.recommendation}</small></div></div>)}{!rows.length && <div className="empty-state"><CheckCircle2 size={22}/> No unusual activity was flagged by the current rules.</div>}</div></Panel>
  </>
}

function Copilot({ messages, input, setInput, busy, onSend }: any) {
  const prompts = ['Summarise my financial performance', 'Why are payments unreconciled?', 'Forecast net cash movement for 30 days', 'Show suspicious transaction patterns']
  return <><PageHeading eyebrow="YOUR FINANCIAL ANALYST" title="FinPilot Copilot" subtitle="Ask questions in plain English. Answers are grounded in the financial records available to the application." right={<span className="ai-status"><i/> Assistant ready</span>}/>
    <div className="copilot-layout"><div className="copilot-main"><div className="chat-header"><div className="copilot-avatar"><Bot size={19}/></div><div><strong>FinPilot Financial Analyst</strong><span>Evidence-based · Financial data only</span></div><span className="panel-chip">{busy ? 'Thinking…' : 'Online'}</span></div><div className="chat-messages">{messages.map((m: AnyRow, i: number) => <div className={`chat-message ${m.role}`} key={i}><div className="message-avatar">{m.role === 'assistant' ? <BrainCircuit size={15}/> : 'S'}</div><div className="message-content"><div className="message-role">{m.role === 'assistant' ? 'FINPILOT' : 'YOU'}</div><p>{m.text}</p>{m.refs?.length > 0 && <div className="message-refs">References: {m.refs.join(', ')}</div>}</div></div>)}{busy && <div className="chat-message assistant"><div className="message-avatar"><BrainCircuit size={15}/></div><div className="typing-dots"><i/><i/><i/></div></div>}</div><form className="chat-input-area" onSubmit={onSend}><input value={input} onChange={e => setInput(e.target.value)} placeholder="Ask about revenue, settlements, cash flow…"/><button disabled={busy || !input.trim()}><ArrowUpRight size={17}/></button></form><div className="chat-disclaimer">FinPilot provides decision support, not professional accounting or investment advice. Verify material financial decisions against source records.</div></div>
      <aside className="copilot-side"><div className="side-card"><div className="side-card-icon"><Sparkles size={17}/></div><h3>Ask better questions</h3><p>Try one of these prompts to explore your business data.</p>{prompts.map(p => <button className="prompt-chip" key={p} onClick={() => setInput(p)}>{p}<ArrowUpRight size={13}/></button>)}</div><div className="side-card context-card"><h3>What FinPilot can access</h3><div><CheckCircle2 size={14}/> Payments and orders</div><div><CheckCircle2 size={14}/> Settlement and refund records</div><div><CheckCircle2 size={14}/> Recorded business expenses</div><div><CheckCircle2 size={14}/> Forecasts and anomaly signals</div></div></aside></div>
  </>
}

function Reports({ summary, onReset, busy }: any) {
  const reports = [{ name: 'Financial summary', detail: 'Key financial metrics and reconciliation exposure', format: 'CSV', href: `${API}/api/reports/summary.csv` }, { name: 'Transaction import template', detail: 'Standard columns for importing your own payment data', format: 'CSV', href: `${API}/api/transactions/template.csv` }]
  return <><PageHeading eyebrow="BUSINESS REPORTING" title="Reports" subtitle="Export a concise financial snapshot or use the standard template to bring in external payment records." right={<Button secondary onClick={onReset} disabled={!!busy}><RefreshCw size={15}/> Reset demo data</Button>}/>
    <div className="report-summary"><div><span>Captured payment value</span><strong>{money(summary?.captured_revenue)}</strong></div><div><span>Refunds processed</span><strong>{money(summary?.refund_total)}</strong></div><div><span>Recorded settlements</span><strong>{money(summary?.net_settlements)}</strong></div><div><span>Unreconciled</span><strong>{summary?.unreconciled_count || 0}</strong></div></div>
    <Panel title="Available exports" subtitle="Files are generated from the records currently loaded in FinPilot."><div className="report-list">{reports.map(r => <div className="report-row" key={r.name}><div className="report-file-icon"><FileSpreadsheet size={20}/></div><div className="report-file-copy"><strong>{r.name}</strong><span>{r.detail}</span></div><span className="format-pill">{r.format}</span><a href={r.href} className="download-link"><Download size={15}/> Download</a></div>)}</div></Panel>
  </>
}

function Integrations({ razorpay, busy, onSync, onRefresh }: any) {
  return <><PageHeading eyebrow="DATA CONNECTIONS" title="Integrations" subtitle="Connect payment data securely. API secrets stay on the backend and are never sent to the browser." right={<Button secondary onClick={onRefresh}><RefreshCw size={15}/> Refresh status</Button>}/>
    <div className="integration-card"><div className="integration-brand"><div className="razorpay-mark">r</div><div><strong>Razorpay</strong><span>Payment gateway · API connection</span></div><StatusPill status={razorpay?.configured ? 'connected' : 'not_connected'}/></div><p className="integration-description">Import payment records from Razorpay using server-side API credentials. Start with Test Mode keys. This integration syncs the payment collection; orders, settlements and bank-statement credits can be imported through the CSV adapters in Reconciliation. Full direct API sync for those sources is future work.</p><div className="integration-detail-grid"><div><span>Connection mode</span><strong>{razorpay?.mode || 'Checking…'}</strong></div><div><span>Available capabilities</span><strong>{(razorpay?.capabilities || []).join(' · ')}</strong></div></div><div className="integration-callout"><AlertTriangle size={16}/><span>Never paste your Razorpay Secret Key into the frontend. Add it to <code>backend/.env</code> on the server.</span></div><div className="integration-actions"><Button onClick={onSync} disabled={!razorpay?.configured || !!busy}><RefreshCw size={15} className={busy ? 'spin' : ''}/> {busy || 'Sync payments'}</Button><a className="text-action" href="https://razorpay.com/docs/api/" target="_blank" rel="noreferrer">Razorpay API docs <ArrowUpRight size={13}/></a></div></div>
    <Panel title="CSV import" subtitle="You can import payment data without connecting an API. Open Transactions and upload a CSV using the provided template."><div className="csv-workflow"><div><div className="workflow-number">01</div><strong>Download template</strong><span>Use the required payment_id, amount_paise and status columns.</span></div><ArrowUpRight size={16}/><div><div className="workflow-number">02</div><strong>Prepare records</strong><span>Keep all monetary amounts in integer paise.</span></div><ArrowUpRight size={16}/><div><div className="workflow-number">03</div><strong>Import and review</strong><span>Imported records are labelled separately from live data.</span></div></div></Panel>
  </>
}

export default App
