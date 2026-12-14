// Enterprise 360 — main application (React 18 + TypeScript)
import { humanize, fmtNum, BarChart, LineChart, DonutChart, RankedBars, ScoreGauge, AnimatedNumber, isNum, pickDimensions, Col, Row, Icon } from "./charts.tsx";

const { useState, useEffect, useRef, useCallback } = React;

// ---------------------------------------------------------------- api

async function api(path: string, init?: any): Promise<any> {
  const r = await fetch(path, init);
  let body: any = null;
  try { body = await r.json(); } catch { /* no body */ }
  if (!r.ok) throw new Error((body && (body.detail || body.message)) || `Request failed (${r.status})`);
  return body;
}

const post = (path: string, payload: any) =>
  api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });

interface Dataset { id: string; name: string; source: string; created_at: string; rows: number; cols: number; layers: string[] }
interface Run { run_id: string; dataset_id: string; dataset: string; at: string; seconds: number; quality: { score: number; null_pct: number; dup_pct: number }; validations: any[]; layers: any; deduped: number }
interface AdminState { me: { email: string; name: string; role: string }; users: any[]; roles: Record<string, string[]>; storage: string }

// ---------------------------------------------------------------- shell

const MODULES: { id: string; icon: string; name: string; desc: string }[] = [
  { id: "integrate", icon: "database", name: "Data", desc: "Bring in CSV, Excel and API data — cleaned automatically" },
  { id: "engineer", icon: "layers", name: "Pipeline", desc: "Run the medallion pipeline and monitor every run" },
  { id: "command", icon: "sparkle", name: "Command Center", desc: "Company health, critical alerts and the AI executive briefing - one screen" },
  { id: "inventory", icon: "shield", name: "Inventory Intelligence", desc: "Days of stock, reorder alerts and dead stock — protect every sale" },
  { id: "sales", icon: "trend", name: "Sales Intelligence", desc: "Revenue, growth leaders, promo lift and product mix — live" },
  { id: "crm", icon: "sun", name: "CRM Intelligence", desc: "Customer segments, loyalty, churn risk and the revenue on the line" },
  { id: "finance", icon: "barchart", name: "Financial Intelligence", desc: "P&L, margins, store profitability and where the money goes" },
  { id: "analytics", icon: "chart", name: "Analytics", desc: "Complete analysis — AI report, automatic charts, answers" },
  { id: "reports", icon: "filetext", name: "Reports", desc: "Polished PDF and Excel analysis reports" },
  { id: "admin", icon: "sliders", name: "Administration", desc: "Team members, roles, request-email routing and platform status" },
];

const TITLES: Record<string, [string, string]> = {
  home: ["Overview", "Your enterprise data platform at a glance"],
  integrate: ["Data Integration", "Upload CSV / Excel files or connect an API"],
  engineer: ["Pipeline", "Run the medallion pipeline and monitor every execution"],
  command: ["AI Business Command Center", "Company health, module status, alerts, opportunities and the AI briefing"],
  inventory: ["Inventory Intelligence", "Days of stock, reorder alerts and dead stock — before you lose a sale"],
  sales: ["Sales Intelligence", "What is selling, what is growing, and what promos actually pay"],
  crm: ["CRM Intelligence", "Who your best customers are, who is drifting, and what it is worth"],
  finance: ["Financial Intelligence", "The whole P&L — revenue to net profit, by month, store and category"],
  analytics: ["Analytics", "Complete analysis — AI report, automatic charts and answers"],
  ml: ["AI Analysis", "Complete executive analysis reports, written by AI"],
  ai: ["AI Intelligence", "Automatic insights, anomalies and answers"],
  viz: ["Visualization", "Bars, columns, trend, pie and donut charts — plus your pinned dashboards"],
  scenario: ["Scenario Analysis", "What-if simulations on your gold data"],
  reports: ["Reporting", "Generate PDF and Excel reports"],
  admin: ["Administration", "Users, roles and permissions"],
  requests: ["Requests", "Approve or reject actions proposed by the AI agent"],
};

function RequestsView(props: ViewProps) {
  const [data, setData] = useState<any>({ pending: [], decided: [], count: 0 });
  const [busy, setBusy] = useState("");
  const load = () => api("/api/requests").then(setData).catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, []);
  const decide = async (id: string, what: "approve" | "reject") => {
    setBusy(id);
    try {
      const r = await post(`/api/requests/${id}/${what}`, {});
      props.toast(what === "approve" ? (r.result || "Action executed") : "Request rejected", "ok");
      load();
    } catch (e: any) { props.toast(e.message, "error"); load(); }
    setBusy("");
  };
  const runAgent = async () => {
    setBusy("agent");
    try {
      const r = await post("/api/agent/run", {});
      const msg = []
        .concat(r.auto ? [`${r.auto} auto action(s)`] : [])
        .concat(r.created ? [`${r.created} request(s) raised`] : [])
        .join(" · ") || "Nothing needs attention — all clear";
      props.toast(msg, "ok");
      load();
    } catch (e: any) { props.toast(e.message, "error"); }
    setBusy("");
  };
  return (
    <div className="stagger">
      <div className="row-between" style={{ marginBottom: 18 }}>
        <div className="row" style={{ gap: 12 }}>
          <div className="ai-avatar lg"><Icon name="sparkle" size={18} /></div>
          <div>
            <div className="chat-title">AI agent requests</div>
            <div className="chat-subtitle">The AI agent watches the whole platform and proposes actions — you approve or reject</div>
          </div>
        </div>
        <button className="btn sm ghost" disabled={!!busy} onClick={runAgent}>
          {busy === "agent" ? <span className="spin"><Icon name="loader" size={13} /></span> : <Icon name="sparkle" size={13} />} Run agent scan
        </button>
      </div>
      {(data.pending || []).length === 0 ? (
        <div className="card">
          <div className="empty"><div className="em-icon"><Icon name="check" size={38} /></div>No pending requests — the agent raises a request whenever the data needs action</div>
        </div>
      ) : (
        (data.pending || []).map((r: any, i: number) => (
          <div key={r.id} className="card req-card" style={{ animationDelay: `${i * 50}ms` }}>
            <div className="row-between">
              <div className="row" style={{ gap: 10 }}>
                <span className={"fdot " + r.severity} />
                <div className="req-title">{r.title}</div>
                <span className="pill neutral">{String(r.action).replace(/_/g, " ")}</span>
              </div>
              <div className="req-when">{String(r.created_at).replace("T", " ").slice(0, 16)}</div>
            </div>
            <div className="req-block"><div className="req-label">What happened</div><div className="req-text">{r.happened}</div></div>
            <div className="req-block"><div className="req-label">Proposed action</div><div className="req-text">{r.action_label} — {r.rationale}</div></div>
            <div className="row" style={{ gap: 10, marginTop: 12 }}>
              <button className="btn sm primary" disabled={busy === r.id} onClick={() => decide(r.id, "approve")}>
                {busy === r.id ? <span className="spin"><Icon name="loader" size={13} /></span> : <Icon name="check" size={13} />} Approve
              </button>
              <button className="btn sm" disabled={busy === r.id} onClick={() => decide(r.id, "reject")}>Reject</button>
            </div>
          </div>
        ))
      )}
      {(data.decided || []).length > 0 && (
        <div className="card section-gap">
          <div className="card-title">Agent activity &amp; decisions</div>
          <table className="tbl">
            <thead><tr><th>Request</th><th>Action</th><th>Status</th><th>Result</th><th>When</th></tr></thead>
            <tbody>
              {(data.decided || []).map((r: any) => (
                <tr key={r.id}>
                  <td style={{ fontWeight: 600 }}>{r.title}</td>
                  <td>{String(r.action).replace(/_/g, " ")}</td>
                  <td><span className={"pill " + (r.status === "approved" ? "good" : r.status === "rejected" ? "bad" : r.status === "auto" ? "neutral" : "warn")}>{r.status === "auto" ? "auto ✓" : r.status}</span></td>
                  <td style={{ fontSize: 11.5, color: "var(--text-dim)" }}>{r.result || "—"}</td>
                  <td style={{ color: "var(--text-faint)", fontSize: 11.5 }}>{String(r.decided_at).replace("T", " ").slice(0, 16)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function App() {
  const [theme, setTheme] = useState(() => localStorage.getItem("e360-theme") || "dark");
  useEffect(() => { document.documentElement.setAttribute("data-theme", theme); localStorage.setItem("e360-theme", theme); }, [theme]);
  const [userMenu, setUserMenu] = useState(false);
  const [userPop, setUserPop] = useState({ top: 0, right: 0 });
  const avRef = useRef<HTMLButtonElement>(null);
  const toggleUser = () => {
    if (!userMenu && avRef.current) {
      const r = avRef.current.getBoundingClientRect();
      setUserPop({ top: r.bottom + 10, right: Math.max(12, window.innerWidth - r.right) });
    }
    setUserMenu(!userMenu);
  };
  const [view, setView] = useState<string>("command");
  const [visited, setVisited] = useState<any>({});
  useEffect(() => { setVisited((v: any) => ({ ...v, [view]: true })); }, [view]);
  const [railOpen, setRailOpen] = useState(true);
  const [reqCount, setReqCount] = useState(0);
  useEffect(() => {
    const loadReq = () => api("/api/requests").then((r: any) => setReqCount(r.count || 0)).catch(() => {});
    loadReq();
    const t = setInterval(loadReq, 60000);
    return () => clearInterval(t);
  }, []);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [admin, setAdmin] = useState<AdminState | null>(null);
  const [toasts, setToasts] = useState<{ id: number; msg: string; type: string }[]>([]);
  const [navDs, setNavDs] = useState<string>("");
  const [cmdOpen, setCmdOpen] = useState(false);
  const [askQ, setAskQ] = useState("");
  const [askBusy, setAskBusy] = useState(false);
  const [askMsgs, setAskMsgs] = useState<any[]>([]);
  const toastSeq = useRef(1);

  const toast = useCallback((msg: string, type = "info") => {
    const id = toastSeq.current++;
    setToasts((t) => [...t, { id, msg, type }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4200);
  }, []);

  const [dataV, setDataV] = useState(0);
  const refreshDatasets = useCallback(async () => {
    try {
      const r = await api("/api/integration/datasets");
      setDatasets(r.datasets || []);
      setDataV((v: number) => v + 1);
    } catch (e: any) { toast(e.message, "error"); }
  }, [toast]);

  useEffect(() => {
    refreshDatasets();
    api("/api/admin/state").then(setAdmin).catch(() => {});
  }, []);

  useEffect(() => {
    const onKey = (e: any) => {
      if ((e.ctrlKey || e.metaKey) && String(e.key).toLowerCase() === "k") { e.preventDefault(); setCmdOpen(true); }
      if (e.key === "Escape") setCmdOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const role = admin?.me?.role || "Admin";
  const canRunPipeline = role !== "Viewer";
  const canManage = role === "Admin";
  const myTeams: string[] | null = (!admin?.me || role === "Admin" || (admin.me as any).teams == null) ? null : ((admin.me as any).teams as string[]);
  const canDecide = role !== "Viewer";

  const nav = (id: string) => setView(id);
  const dsId = (kw: string) => { const d = datasets.find((x: any) => x.name.toLowerCase().includes(kw)); return (d || {}).id || ""; };
  const openAnalyze = (id: string) => { setNavDs(id); setView("analytics"); };

  const shellProps = { datasets, refreshDatasets, toast, role, canRunPipeline, canManage, canDecide, myTeams, dataV, nav };

  const askSend = (preset?: string) => {
    const q = (preset != null ? preset : askQ).trim();
    if (!q || askBusy) return;
    setAskQ("");
    const hist = askMsgs;
    setAskMsgs([...hist, { role: "user", text: q }]);
    setAskBusy(true);
    post("/api/ai/ask-any", {
      question: q,
      history: hist.slice(-6).map((m: any) => ({ role: m.role, text: m.text })),
    })
      .then((r: any) => {
        setAskMsgs((prev: any[]) => [...prev, { role: "ai", text: (r && r.answer) || "No answer received.", tag: (r && r.engine) || "" }]);
        setAskBusy(false);
      })
      .catch(() => {
        setAskMsgs((prev: any[]) => [...prev, { role: "ai", text: "Sorry — I could not answer right now. Please try again." }]);
        setAskBusy(false);
      });
  };

  return (
    <React.Fragment>
      <div className="aurora" />
      <div className="grid-lines" />
      <div className="shell">
        <nav className={"rail reveal" + (railOpen ? "" : " collapsed")}>
          <div className="brand">
            <div className="brand-logo">360</div>
            {railOpen && <div><div className="brand-name">Enterprise 360</div><div className="brand-sub">Data Platform</div></div>}
          </div>
          {[["Command", ["command", "engineer"]], ["Intelligence", ["sales", "crm", "inventory", "finance"].filter((id) => !myTeams || myTeams.includes(id))], ["Output", ["reports"]], ...(canManage ? [["Manage", ["admin"]]] : [])].map(([label, ids]: any) => (
            <React.Fragment key={label}>
              {railOpen && <div className="nav-section">{label}</div>}
              {(ids as string[]).map((id) => {
                const m = MODULES.find((x) => x.id === id);
                if (!m) return null;
                return (
                  <div key={m.id} className={"nav-item" + (view === m.id ? " active" : "")} onClick={() => nav(m.id)}>
                    <span className="nav-icon"><Icon name={m.icon} size={17} /></span><span className="nav-label">{m.name}</span>{m.id === "requests" && reqCount > 0 && <span className="nav-badge">{reqCount > 9 ? "9+" : reqCount}</span>}
                  </div>
                );
              })}
            </React.Fragment>
          ))}
          <div className="rail-footer"><span className="rail-foot-dot" /><span>{admin ? admin.storage : "Connecting…"}</span></div>
        </nav>
        <div className="main">
          <header className="topbar">
            <button className="hamburger" onClick={() => setRailOpen(!railOpen)}><Icon name="menu" size={18} /></button>
            <div>
              <div className="page-title">{(TITLES[view] || TITLES.home)[0]}</div>
              <div className="page-sub">{(TITLES[view] || TITLES.home)[1]}</div>
            </div>
            <div className="topbar-spacer" />
            <button className="btn sm ghost" onClick={() => setTheme(theme === "dark" ? "light" : "dark")} title="Toggle light / dark theme"><Icon name={theme === "dark" ? "sun" : "moon"} size={15} /></button>
            <button className="topbar-ai" onClick={() => setCmdOpen(true)} title="Ask Genie — your platform assistant"><span className="ai-avatar"><Icon name="sparkle" size={13} /></span><span>Ask Genie</span><kbd>Ctrl K</kbd></button>
            {admin && (
              <div className="user-wrap">
                <button className="avatar-btn" ref={avRef} onClick={toggleUser} title={admin.me.name}>
                  {(admin.me.name || "U")[0].toUpperCase()}
                </button>
                {userMenu && ReactDOM.createPortal(
                  <>
                    <div className="pop-underlay" onClick={() => setUserMenu(false)} />
                    <div className="user-pop" style={{ top: userPop.top, right: userPop.right }}>
                      <div className="user-pop-name">{admin.me.name}</div>
                      <div className="user-pop-mail">{admin.me.email}</div>
                      <div className="pill grad">{admin.me.role}</div>
                    </div>
                  </>,
                  document.body
                )}
              </div>
            )}
          </header>
          <main className="content">
            <div className="page-enter">
              {view === "home" && <HomeView datasets={datasets} onNav={nav} onAnalyze={openAnalyze} />}
              {view === "integrate" && <IntegrateView {...shellProps} />}
              {view === "engineer" && <EngineerView {...shellProps} />}
              {(visited.command || view === "command") && (
                <div style={{ display: view === "command" ? "block" : "none" }}><CommandCenterView {...shellProps} /></div>
              )}
              {(visited.inventory || view === "inventory") && (
                <div style={{ display: view === "inventory" ? "block" : "none" }}>
                  <SignalFeed mod="inventory" nav={nav} />
                  <InventoryView {...shellProps} />
                  </div>
              )}
              {(visited.sales || view === "sales") && (
                <div style={{ display: view === "sales" ? "block" : "none" }}>
                  <SignalFeed mod="sales" nav={nav} />
                  <SalesView {...shellProps} />
                </div>
              )}
              {(visited.crm || view === "crm") && (
                <div style={{ display: view === "crm" ? "block" : "none" }}>
                  <SignalFeed mod="crm" nav={nav} />
                  <CrmView {...shellProps} />
                  </div>
              )}
              {(visited.finance || view === "finance") && (
                <div style={{ display: view === "finance" ? "block" : "none" }}>
                  <SignalFeed mod="finance" nav={nav} />
                  <FinanceView {...shellProps} />
                  </div>
              )}
              {(visited.analytics || view === "analytics") && (
                <div style={{ display: view === "analytics" ? "block" : "none" }}><AnalyticsView {...shellProps} initialDs={navDs} /></div>
              )}
              {view === "ai" && <AIView {...shellProps} />}
              {view === "viz" && <VizView {...shellProps} />}
              {view === "scenario" && <ScenarioView {...shellProps} />}
              {view === "reports" && <ReportsView {...shellProps} />}
              {view === "requests" && <RequestsView {...shellProps} />}
              {view === "admin" && <AdminView admin={admin} setAdmin={setAdmin} toast={toast} canManage={canManage} />}
            </div>
          </main>
        </div>
      </div>
      {cmdOpen && (
        <div className="ask-backdrop" onClick={() => setCmdOpen(false)}>
          <div className="ask-drawer" onClick={(e: any) => e.stopPropagation()}>
            <div className="ask-head">
              <span className="ai-avatar lg"><Icon name="sparkle" size={18} /></span>
              <div className="ask-head-txt">
                <div className="ask-title">Ask Genie</div>
                <div className="ask-sub">Chat about anything — data questions answered by Databricks Genie</div>
              </div>
              <button className="ask-close" onClick={() => setCmdOpen(false)} title="Close (Esc)"><Icon name="x" size={14} /></button>
            </div>
            <div className="ask-body">
              {!askMsgs.length && (
                <div className="ask-sugs">
                  {["Which outlet has the highest sales?", "What are the top selling items?", "Which customers are at churn risk?", "What are the biggest operating expenses?"].map((q: string) => (
                    <button key={q} className="ask-sug" onClick={() => askSend(q)}><Icon name="sparkle" size={12} />{q}</button>
                  ))}
                </div>
              )}
              {askMsgs.map((m: any, i2: number) => (
                m.role === "user"
                  ? <div key={i2} className="ask-msg me">{m.text}</div>
                  : <div key={i2} className="ask-row"><span className="ai-avatar sm"><Icon name="sparkle" size={10} /></span><div className="ask-msg ai">{m.text}{m.tag === "genie" && <div style={{ marginTop: 6, fontSize: 10.5, opacity: 0.65, fontWeight: 600 }}>✦ answered by Databricks Genie</div>}</div></div>
              ))}
              {askBusy && (
                <div className="ask-row"><span className="ai-avatar sm"><Icon name="sparkle" size={10} /></span><div className="ask-msg ai ask-dots"><span /><span /><span /></div></div>
              )}
            </div>
            <div className="ask-input-row">
              <input className="ask-input" placeholder="Ask anything…" value={askQ}
                onChange={(e: any) => setAskQ(e.target.value)}
                onKeyDown={(e: any) => { if (e.key === "Enter") askSend(); }} />
              <button className="ask-send" disabled={askBusy} onClick={() => askSend()} title="Send"><Icon name="send" size={14} /></button>
            </div>
          </div>
        </div>
      )}
      <div className="toast-zone">
        {toasts.map((t) => (
          <div key={t.id} className={"toast " + t.type}>{t.type === "error" ? <Icon name="alert" size={15} /> : t.type === "success" ? <Icon name="check" size={15} /> : <Icon name="info" size={15} />}{t.msg}</div>
        ))}
      </div>
    </React.Fragment>
  );
}

// ---------------------------------------------------------------- shared bits

interface ViewProps { datasets: Dataset[]; refreshDatasets: () => void; toast: (m: string, t?: string) => void; role: string; canRunPipeline: boolean; canManage: boolean; canDecide?: boolean; myTeams?: string[] | null; initialDs?: string; dataV?: number; nav?: (id: string) => void }

function DatasetPicker(props: { datasets: Dataset[]; value: string; onChange: (v: string) => void; label?: string }) {
  return (
    <div>
      {props.label && <label className="fld">{props.label}</label>}
      <select className="fld" value={props.value} onChange={(e: any) => props.onChange(e.target.value)}>
        <option value="">Choose a dataset…</option>
        {props.datasets.map((d) => <option key={d.id} value={d.id}>{d.name} · {d.rows} rows</option>)}
      </select>
    </div>
  );
}

function EmptyDatasets(props: { onNav?: () => void }) {
  return (
    <div className="card empty">
      <div className="em-icon"><Icon name="database" size={38} /></div>
      <div style={{ fontWeight: 700, marginBottom: 6 }}>No datasets yet</div>
      <div style={{ fontSize: 12.5 }}>Upload a CSV or Excel file, or connect an API, to get started.</div>
      {props.onNav && <div style={{ marginTop: 16 }}><button className="btn primary" onClick={props.onNav}>Go to Data Integration</button></div>}
    </div>
  );
}

// ---------------------------------------------------------------- home

function HomeView(props: { datasets: Dataset[]; onNav: (id: string) => void; onAnalyze: (id: string) => void }) {
  const [runs, setRuns] = useState<Run[]>([]);
  const [health, setHealth] = useState<any>(null);
  const [alerts, setAlerts] = useState<any[]>([]);
  const [goals, setGoals] = useState<any[]>([]);
  const [scenarios, setScenarios] = useState<any[]>([]);
  const [decisions, setDecisions] = useState<any[]>([]);
  useEffect(() => {
    api("/api/engineering/runs").then((r) => setRuns(r.runs || [])).catch(() => {});
    api("/api/health").then(setHealth).catch(() => {});
    api("/api/alerts/smart").then((r) => setAlerts(r.alerts || [])).catch(() => {});
    api("/api/goals").then((r) => setGoals(r.goals || [])).catch(() => {});
    api("/api/scenarios").then((r) => setScenarios(r.scenarios || [])).catch(() => {});
    api("/api/decisions").then((r) => setDecisions(r.decisions || [])).catch(() => {});
  }, [props.datasets.length]);
  const bestQ = runs.length ? Math.max(...runs.map((r) => r.quality.score)) : null;
  const gsSteps = [props.datasets.length > 0, runs.length > 0, props.datasets.some((d) => d.layers.indexOf("gold") >= 0)];
  const gsDone = gsSteps.filter(Boolean).length;
  const heroScore = runs.length ? runs[0].quality.score : null;
  const heroVerdict = heroScore === null ? "none" : heroScore >= 85 ? "good" : heroScore >= 60 ? "warn" : "bad";
  return (
    <div className="stagger">
      <div className={"card health-bar hero-banner v-" + heroVerdict}>
        {(() => {
          const latest = runs[0];
          const score = latest ? latest.quality.score : null;
          const verdict = score === null ? "none" : score >= 85 ? "good" : score >= 60 ? "warn" : "bad";
          const vText = score === null ? "No pipelines yet" : verdict === "good" ? "Data healthy" : verdict === "warn" ? "Needs review" : "Attention required";
          const mins = latest ? Math.max(0, Math.round((Date.now() - new Date(latest.at).getTime()) / 60000)) : null;
          const fresh = mins === null ? "—" : mins < 1 ? "just now" : mins < 60 ? `${mins}m ago` : mins < 1440 ? `${Math.round(mins / 60)}h ago` : `${Math.round(mins / 1440)}d ago`;
          const goldCount = props.datasets.filter((d) => d.layers.indexOf("gold") >= 0).length;
          const totalRows = props.datasets.reduce((a, d) => a + d.rows, 0);
          return (
            <React.Fragment>
              <div className="hero-ring-wrap">
                <svg className="score-ring" viewBox="0 0 84 84">
                  <circle cx="42" cy="42" r="34" className="ring-bg" />
                  <circle cx="42" cy="42" r="34" className={"ring-fg " + verdict} style={{ strokeDasharray: 214, strokeDashoffset: 214 * (1 - (score === null ? 0 : score / 100)) }} />
                </svg>
                <div className="ring-center"><b>{score === null ? "—" : score}</b><span>/ 100</span></div>
              </div>
              <div className="health-verdict">
                <span className={"dot " + (verdict === "good" ? "ok" : verdict === "warn" ? "warn" : verdict === "bad" ? "bad" : "idle")} />
                <div>
                  <div className="health-title">{vText}</div>
                  <div className="health-sub">{latest ? `Latest pipeline scored ${score}/100 · ran ${fresh}` : "Run a pipeline to start monitoring quality"}</div>
                </div>
              </div>
              <div className="health-stats">
                <div className="h-stat"><Icon name="check" size={15} /><div><b>{score === null ? "—" : score}</b>/100<div className="h-sub">quality score</div></div></div>
                <div className="h-stat"><Icon name="layers" size={15} /><div><b>{goldCount}/{props.datasets.length}</b><div className="h-sub">gold-ready</div></div></div>
                <div className="h-stat"><Icon name="database" size={15} /><div><b>{fmtNum(totalRows)}</b><div className="h-sub">managed rows</div></div></div>
                <div className="h-stat"><Icon name="clock" size={15} /><div><b>{fresh}</b><div className="h-sub">since last run</div></div></div>
              </div>
              <div className="hero-spark">
                {runs.slice(0, 10).reverse().map((r, k) => (
                  <span key={r.run_id} className={"spark-bar " + (r.quality.score >= 85 ? "g" : r.quality.score >= 60 ? "w" : "b")} style={{ height: Math.max(4, Math.min(26, r.quality.score / 3.85)) }} title={`run ${r.run_id} · ${r.quality.score}/100`} />
                ))}
                <span className="hero-spark-label">quality · last {Math.min(runs.length, 10)} runs</span>
              </div>
            </React.Fragment>
          );
        })()}
      </div>
      <div className="kpi-grid kpi-compact" style={{ marginBottom: 18 }}>
        <div className="card kpi-card link" onClick={() => props.onNav("integrate")}><div className="kpi-icon"><Icon name="database" size={15} /></div><div className="kpi-label">Data streams</div><div className="kpi-value"><AnimatedNumber value={props.datasets.length} /></div><div className="kpi-trend">integrated sources</div></div>
        <div className="card kpi-card link" onClick={() => props.onNav("engineer")}><div className="kpi-icon"><Icon name="play" size={15} /></div><div className="kpi-label">Pipeline runs</div><div className="kpi-value"><AnimatedNumber value={runs.length} /></div><div className="kpi-trend">medallion executions</div></div>
        <div className="card kpi-card link" onClick={() => props.onNav("engineer")}><div className="kpi-icon"><Icon name="check" size={15} /></div><div className="kpi-label">Best quality</div><div className="kpi-value">{bestQ === null ? "—" : <AnimatedNumber value={bestQ} unit="" />}<span className="unit">/100</span></div><div className="kpi-trend">data quality score</div></div>
        <div className="card kpi-card"><div className="kpi-icon"><Icon name="layers" size={15} /></div><div className="kpi-label">Storage</div><div className="kpi-value" style={{ fontSize: 21 }}>{health ? (health.storage === "volume" ? "Governed" : "Local") : "…"}</div><div className="kpi-trend">{health ? (health.storage === "volume" ? "Unity Catalog volume" : "app-local (no volume access)") : "connecting"}</div></div>
        <div className="card kpi-card link" onClick={() => props.onNav("reports")}>
          <div className="kpi-icon"><Icon name="alert" size={15} /></div>
          <div className="kpi-label">Smart alerts</div>
          <div className="kpi-value"><AnimatedNumber value={(alerts || []).length} /></div>
          <div className="kpi-trend">{(alerts || []).filter((a: any) => a.status === "triggered").length ? `${(alerts || []).filter((a: any) => a.status === "triggered").length} triggered` : "all healthy"}</div>
        </div>
        <div className="card kpi-card link" onClick={() => props.onNav("analytics")}>
          <div className="kpi-icon"><Icon name="check" size={15} /></div>
          <div className="kpi-label">Goals</div>
          <div className="kpi-value"><AnimatedNumber value={(goals || []).length} /></div>
          <div className="kpi-trend">targets being tracked</div>
        </div>
        <div className="card kpi-card link" onClick={() => props.onNav("analytics")}>
          <div className="kpi-icon"><Icon name="table" size={15} /></div>
          <div className="kpi-label">Scenarios</div>
          <div className="kpi-value"><AnimatedNumber value={(scenarios || []).length} /></div>
          <div className="kpi-trend">what-if comparisons</div>
        </div>
        <div className="card kpi-card link" onClick={() => props.onNav("analytics")}>
          <div className="kpi-icon"><Icon name="filetext" size={15} /></div>
          <div className="kpi-label">Decisions</div>
          <div className="kpi-value"><AnimatedNumber value={(decisions || []).length} /></div>
          <div className="kpi-trend">logged notes</div>
        </div>
        <div className="card kpi-card link" onClick={() => props.onNav("analytics")}>
          <div className="kpi-icon"><Icon name="sparkle" size={15} /></div>
          <div className="kpi-label">Ask Genie</div>
          <div className="kpi-value">AI</div>
          <div className="kpi-trend">natural-language answers</div>
        </div>
        <div className="card kpi-card link" onClick={() => props.onNav("analytics")}>
          <div className="kpi-icon"><Icon name="bulb" size={15} /></div>
          <div className="kpi-label">Why analysis</div>
          <div className="kpi-value">η²</div>
          <div className="kpi-trend">impact decomposition</div>
        </div>
      </div>
      <div className="card">
        <div className="row-between">
          <div>
            <div className="card-title">Getting started</div>
            <div className="card-sub">Three steps from raw data to decisions</div>
          </div>
          <span className="pill grad">{gsDone} of 3 done</span>
        </div>
        <div className="gs-steps">
        {([
          { icon: "database", title: "1 · Integrate data", desc: "Upload a CSV or Excel file, or connect an API", action: "Integrate data", id: "integrate" },
          { icon: "layers", title: "2 · Run the pipeline", desc: "Clean, validate and build gold-layer metrics", action: "Run a pipeline", id: "engineer" },
          { icon: "sparkle", title: "3 · Explore and decide", desc: "KPIs, forecasts, AI insights and reports", action: "Open analytics", id: "analytics" },
        ] as any[]).map((s, i) => (
          <React.Fragment key={i}>
            <div className={"gs-step enter" + (gsSteps[i] ? " done" : "")} style={{ animationDelay: `${i * 90}ms` }} onClick={() => props.onNav(s.id)}>
              <div className="gs-num"><Icon name={gsSteps[i] ? "check" : s.icon} size={18} /></div>
              <div className="gs-step-body">
                <div className="gs-title">{s.title}{gsSteps[i] ? " — complete" : ""}</div>
                <div className="module-desc">{s.desc}</div>
                <span className="gs-cta">{gsSteps[i] ? "View" : s.action}<Icon name="play" size={11} /></span>
              </div>
            </div>
            {i < 2 && <div className="gs-arrow"><Icon name="play" size={13} /></div>}
          </React.Fragment>
        ))}
        </div>
        <div className="gs-progress"><div className="gs-progress-fill" style={{ width: `${(gsDone / 3) * 100}%` }} /></div>
      </div>
      <div className="two-col">
        <div className="card">
          <div className="row-between">
            <div className="card-title">Your business data</div>
            <button className="btn sm" onClick={() => props.onNav("engineer")}>Pipeline →</button>
          </div>
          <div className="card-sub">Sales and inventory streams — combined automatically in every view</div>
          {props.datasets.length === 0 ? (
            <div className="empty"><div className="em-icon"><Icon name="database" size={38} /></div>Nothing yet — your uploads will appear here</div>
          ) : (
            <div className="ds-grid ds-grid-compact">
              {props.datasets.slice(0, 4).map((d, i) => (
                <div key={d.id} className="ds-card" style={{ animationDelay: `${i * 50}ms` }}>
                  <div className="row-between">
                    <div className="row" style={{ gap: 10 }}>
                      <div className="ds-avatar">{domainLabel(d).charAt(0).toUpperCase()}</div>
                      <div>
                        <div className="ds-name">{domainLabel(d)}</div>
                        <div className="ds-meta">{humanize(d.name)}</div>
                        <div className="ds-meta"><span className="pill neutral">{domainLabel(d) === "Sales" ? "all sales combined" : domainLabel(d) === "Inventory" ? "all inventory combined" : String(d.source).split(":")[0]}</span></div>
                      </div>
                    </div>
                  </div>
                  <div className="ds-stats">
                    <div><b>{fmtNum(d.rows)}</b><span>rows</span></div>
                    <div><b>{d.cols}</b><span>columns</span></div>
                    <div style={{ marginLeft: "auto", alignSelf: "center" }}><button className="btn sm primary" onClick={() => props.onAnalyze(d.id)}>Analyze →</button></div>
                  </div>
                  <div className="layer-flow">
                    {["bronze", "silver", "gold"].map((l, k) => (
                      <React.Fragment key={l}>
                        {k > 0 && <span className="lf-link" />}
                        <div className={"lf-step" + (d.layers.indexOf(l) >= 0 ? " done" : "")}><span className="lf-dot" />{l}</div>
                      </React.Fragment>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
        <div className="card">
          <div className="row-between">
            <div className="card-title">Recent pipeline runs</div>
            <button className="btn sm" onClick={() => props.onNav("engineer")}>Open Pipeline</button>
          </div>
          <div className="card-sub">Latest medallion executions with quality scores</div>
          {runs.length === 0 ? (
            <div className="empty"><div className="em-icon"><Icon name="clock" size={38} /></div>No pipeline runs yet — run one to see quality scores here</div>
          ) : (
            <table className="tbl">
              <thead><tr><th>Run</th><th>Dataset</th><th>Quality</th><th className="num">Gold rows</th><th className="num">Time</th><th>When</th></tr></thead>
              <tbody>
                {runs.slice(0, 5).map((r, i) => (
                  <tr key={r.run_id} className="enter" style={{ animationDelay: `${i * 40}ms` }}>
                    <td><span className="chip">{r.run_id}</span></td>
                    <td style={{ fontWeight: 600 }}>{humanize(r.dataset)}</td>
                    <td><span className={"pill " + (r.quality.score >= 85 ? "good" : r.quality.score >= 60 ? "warn" : "bad")}>{r.quality.score}</span></td>
                    <td className="num">{r.layers.gold}</td>
                    <td className="num">{r.seconds}s</td>
                    <td style={{ color: "var(--text-faint)", fontSize: 11.5 }}>{String(r.at).replace("T", " ").slice(0, 16)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- integrate

function IntegrateView(props: ViewProps) {
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState(false);
  const [url, setUrl] = useState("");
  const [apiName, setApiName] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  const upload = async (file: File) => {
    if (!file) return;
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const r = await api("/api/integration/upload", { method: "POST", body: fd });
      if (r.mode === "appended") props.toast(`Added ${fmtNum(r.appended)} rows to your sales stream — every page updated`, "success");
      else if (r.mode === "stock-updated") props.toast(`Stock levels refreshed for ${r.updated_lines} store-SKU lines — every page updated`, "success");
      else props.toast(`${r.dataset.name} integrated — ${r.dataset.rows} rows`, "success");
      props.refreshDatasets();
    } catch (e: any) { props.toast(e.message, "error"); }
    setBusy(false);
  };

  const simulate = async (days: number) => {
    setBusy(true);
    try {
      const r = await post("/api/retail/simulate", { days });
      props.toast(`Day simulated: ${String(r.date).slice(0, 10)} — ${fmtNum(r.added)} transactions, ₹${Math.round(r.revenue).toLocaleString("en-IN")} — every page updated`, "success");
      props.refreshDatasets();
    } catch (e: any) { props.toast(e.message, "error"); }
    setBusy(false);
  };

  const connect = async () => {
    if (!url.trim()) return;
    setBusy(true);
    try {
      const r = await post("/api/integration/connect", { url: url.trim(), name: apiName.trim() });
      props.toast(`${r.dataset.name} connected — ${r.dataset.rows} rows`, "success");
      setUrl(""); setApiName("");
      props.refreshDatasets();
    } catch (e: any) { props.toast(e.message, "error"); }
    setBusy(false);
  };

  const remove = async (id: string) => {
    try { await api(`/api/integration/datasets/${id}`, { method: "DELETE" }); props.toast("Dataset removed"); props.refreshDatasets(); }
    catch (e: any) { props.toast(e.message, "error"); }
  };

  const total = props.datasets.reduce((a, d) => a + d.rows, 0);
  const goldN = props.datasets.filter((d) => d.layers.indexOf("gold") >= 0).length;
  return (
    <div className="stagger">
      <div className="view-head">
        <div>
          <div className="view-title">Data integration</div>
          <div className="view-sub">Bring data in, or generate it — sales and stock merge into your existing streams and every page updates instantly</div>
        </div>
        <div className="head-stats">
          <div className="h-stat"><Icon name="database" size={15} /><div><b>{props.datasets.length}</b><div className="h-sub">sources</div></div></div>
          <div className="h-stat"><Icon name="table" size={15} /><div><b>{fmtNum(total)}</b><div className="h-sub">rows managed</div></div></div>
          <div className="h-stat"><Icon name="layers" size={15} /><div><b>{goldN}/{props.datasets.length}</b><div className="h-sub">gold-ready</div></div></div>
        </div>
      </div>
      <div className="two-col">
        <div className="card">
          <div className="card-title">Upload a file</div>
          <div className="card-sub">CSV or Excel — sales files merge into your stream, stock files refresh inventory, all pages update instantly</div>
          <div
            className={"dz2" + (drag ? " drag" : "")}
            onClick={() => fileRef.current && fileRef.current.click()}
            onDragOver={(e: any) => { e.preventDefault(); setDrag(true); }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e: any) => { e.preventDefault(); setDrag(false); const f = e.dataTransfer.files[0]; if (f) upload(f); }}
          >
            <div className="dz2-icon">{busy ? <span className="spin"><Icon name="loader" size={26} /></span> : <Icon name="upload" size={26} />}</div>
            <div className="dz2-title">{busy ? "Processing your data…" : "Drop your file here"}</div>
            <div className="dz2-sub">or click to browse · .csv · .xlsx · .xls</div>
          </div>
          <input ref={fileRef} type="file" accept=".csv,.xlsx,.xls" style={{ display: "none" }} onChange={(e: any) => upload(e.target.files[0])} />
          <div className="flow-steps">
            <div className="fs-step"><Icon name="upload" size={12} /> Upload</div><span className="fs-sep">→</span>
            <div className="fs-step"><Icon name="check" size={12} /> Auto-clean</div><span className="fs-sep">→</span>
            <div className="fs-step"><Icon name="layers" size={12} /> Bronze layer</div>
          </div>
        </div>
        <div className="card">
          <div className="card-title">Generate new data</div>
          <div className="card-sub">Simulate the next day of retail activity — transactions consistent with your history, stock consumed from the shelves, every page updated instantly</div>
          <div className="row" style={{ gap: 10, marginTop: 12 }}>
            <button className="btn primary" disabled={busy} onClick={() => simulate(1)}>
              {busy ? <span className="spin"><Icon name="loader" size={13} /></span> : <Icon name="play" size={13} />} Simulate next day
            </button>
            <button className="btn" disabled={busy} onClick={() => simulate(7)}>+7 days</button>
          </div>
          <div className="card-sub" style={{ marginTop: 10 }}>Use it in the demo: click once, watch revenue, stock levels and reorder alerts change live.</div>
        </div>
        <div className="card">
          <div className="card-title">Connect an API</div>
          <div className="card-sub">Pull JSON or CSV from any endpoint — profiled and stored as bronze data</div>
          <label className="fld">API URL</label>
          <input className="fld" placeholder="https://api.example.com/data" value={url} onChange={(e: any) => setUrl(e.target.value)} onKeyDown={(e: any) => { if (e.key === "Enter") connect(); }} />
          <label className="fld">Name (optional)</label>
          <input className="fld" placeholder="Sales API" value={apiName} onChange={(e: any) => setApiName(e.target.value)} onKeyDown={(e: any) => { if (e.key === "Enter") connect(); }} />
          <button className="btn primary" style={{ width: "100%", marginTop: 16, justifyContent: "center" }} disabled={busy || !url.trim()} onClick={connect}>
            {busy ? "Connecting…" : "Connect source"}
          </button>
          <div className="flow-steps">
            <div className="fs-step"><Icon name="play" size={12} /> Fetch</div><span className="fs-sep">→</span>
            <div className="fs-step"><Icon name="chart" size={12} /> Profile</div><span className="fs-sep">→</span>
            <div className="fs-step"><Icon name="layers" size={12} /> Bronze layer</div>
          </div>
        </div>
      </div>
      <div className="card">
        <div className="row-between">
          <div>
            <div className="card-title">Integrated datasets</div>
            <div className="card-sub">{props.datasets.length} source{props.datasets.length === 1 ? "" : "s"} connected to the platform</div>
          </div>
        </div>
        {props.datasets.length === 0 ? (
          <div className="empty"><div className="em-icon"><Icon name="database" size={38} /></div>Nothing integrated yet — upload or connect above</div>
        ) : (
          <div className="ds-grid">
            {props.datasets.map((d, i) => (
              <div key={d.id} className="ds-card" style={{ animationDelay: `${i * 50}ms` }}>
                <div className="row-between">
                  <div className="row" style={{ gap: 12 }}>
                    <div className="ds-avatar">{humanize(d.name).charAt(0).toUpperCase()}</div>
                    <div>
                      <div className="ds-name">{humanize(d.name)}</div>
                      <div className="ds-meta"><span className="pill neutral">{String(d.source).split(":")[0]}</span></div>
                    </div>
                  </div>
                  <button className="btn sm danger" onClick={() => remove(d.id)}>Remove</button>
                </div>
                <div className="ds-stats">
                  <div><b>{fmtNum(d.rows)}</b><span>rows</span></div>
                  <div><b>{d.cols}</b><span>columns</span></div>
                  <div><b>{d.layers.length}</b><span>layers</span></div>
                  <div style={{ marginLeft: "auto", alignSelf: "center", textAlign: "right" }}><span style={{ fontSize: 10.5, color: "var(--text-faint)" }}>added {String(d.created_at).slice(0, 10)}</span></div>
                </div>
                <div className="layer-flow">
                  {["bronze", "silver", "gold"].map((l, k) => (
                    <React.Fragment key={l}>
                      {k > 0 && <span className="lf-link" />}
                      <div className={"lf-step" + (d.layers.indexOf(l) >= 0 ? " done" : "")}><span className="lf-dot" />{l}</div>
                    </React.Fragment>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- engineer

function EngineerView(props: ViewProps) {
  const [ds, setDs] = useState("");
  useEffect(() => { if (!ds && props.datasets.length) setDs((props.datasets.find((d) => /sales/i.test(d.name)) || props.datasets[0]).id); }, [props.datasets]);
  const [running, setRunning] = useState(false);
  const [step, setStep] = useState(-1);
  const [result, setResult] = useState<Run | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [schedH, setSchedH] = useState(24);
  const [showHist, setShowHist] = useState(false);

  const refreshRuns = useCallback(() => { api("/api/engineering/runs").then((r) => setRuns(r.runs || [])).catch(() => {}); }, []);
  const [combined, setCombined] = useState<any>(null);
  useEffect(() => { api("/api/engineering/combined").then(setCombined).catch(() => {}); }, []);
  const [mon, setMon] = useState<any>(null);
  const loadMon = useCallback(() => { api("/api/monitor/pipelines").then(setMon).catch(() => {}); }, []);
  useEffect(() => {
    loadMon();
    const t = setInterval(loadMon, 60000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => { if (!result && runs.length) setResult(runs.find((r) => r.dataset_id === ds) || runs[0]); }, [runs, ds]);
  useEffect(() => { refreshRuns(); }, []);

  const run = async () => {
    setRunning(true); setStep(0); setResult(null);
    const t1 = setTimeout(() => setStep(1), 1500);
    const t2 = setTimeout(() => setStep(2), 3000);
    try {
      const r = await post("/api/engineering/run-all", {});
      setStep(3);
      if (r.combined) setCombined(r.combined);
      props.refreshDatasets();
      refreshRuns(); loadMon();
      const ok = (r.runs || []).filter((x: any) => !x.error).length;
      props.toast(`All pipelines re-run — ${ok}/${(r.runs || []).length} datasets re-levelled through bronze → silver → gold`, "success");
    } catch (e: any) {
      props.toast(e.message, "error");
      setStep(-1);
    } finally {
      clearTimeout(t1); clearTimeout(t2); setRunning(false);
    }
  };

  const layers = ["bronze", "silver", "gold"];
  const counts = combined;  // medal = the whole lake, not one dataset

  if (props.datasets.length === 0) return <EmptyDatasets onNav={() => {}} />;
  return (
    <div className="stagger">
      <div className="card br-hero">
        <div className="br-hero-glow" />
        <div className="row-between br-hero-row">
          <div className="row" style={{ gap: 16 }}>
            <div className="br-hero-badge"><Icon name="layers" size={17} /></div>
            <div>
              <div className="br-hero-kicker">PIPELINE CONTROL TOWER</div>
              <div className="br-hero-title">Data Pipeline</div>
              <div className="br-hero-sub">Medallion automation — new days generate themselves, data flows bronze → silver → gold on schedule</div>
            </div>
          </div>
          <div className="row" style={{ gap: 8 }}>
            <select className="fld" value={schedH} onChange={(e: any) => setSchedH(Number(e.target.value))} style={{ width: 160, margin: 0, padding: "8px 12px" }}>
              <option value={1}>Every 1 hour</option>
              <option value={6}>Every 6 hours</option>
              <option value={12}>Every 12 hours</option>
              <option value={24}>Daily</option>
            </select>
            <button className="btn sm ghost" disabled={!props.canRunPipeline} onClick={async () => {
              try {
                for (const d of props.datasets) { await post("/api/schedule", { dataset_id: d.id, interval_hours: schedH }); }
                props.toast(schedH === 24 ? "Pipeline scheduled — runs daily, in line with the automated daily pipeline" : `Pipeline scheduled — runs every ${schedH} hour${schedH === 1 ? "" : "s"}`, "success");
              } catch (e: any) { props.toast(e.message, "error"); }
            }}>
              <Icon name="clock" size={13} /> Schedule pipeline
            </button>
          </div>
        </div>
        <div className="br-hero-strip">
          <div className="br-stat"><span>DATA STREAMS</span><b>{props.datasets.length}</b></div>
          <div className="br-stat"><span>ROWS MANAGED</span><b>{fmtNum(props.datasets.reduce((a, d) => a + d.rows, 0))}</b></div>
          <div className="br-stat"><span>RUNS · 24H</span><b>{(mon?.kpis?.runs_24h) ?? "—"}</b></div>
          <div className="br-stat"><span>AVG DURATION</span><b>{(mon?.kpis?.avg_seconds ?? "—")}s</b></div>
        </div>
      </div>
      <div className="card">
        <div className="row-between">
          <div className="row" style={{ gap: 10 }}>
            {combined && <span className="pill accent">All {combined.datasets} datasets · whole lake</span>}
          </div>
          <button className="btn primary" disabled={running || !props.canRunPipeline} onClick={run}>
            {running ? <span className="spin"><Icon name="loader" size={13} /></span> : <Icon name="play" size={13} />} {running ? "Running pipeline…" : "Run pipeline"}
          </button>
        </div>
        {!props.canRunPipeline && <div style={{ fontSize: 11.5, color: "var(--warn)", marginTop: 10 }}>Your role (Viewer) cannot run pipelines — ask an Admin for Analyst access.</div>}
        <div className="medallion">
          {layers.map((l, i) => (
            <div key={l} className={"medal-node" + (step >= i && step !== -1 ? " active" : "") + (step > i ? " done" : "")} data-layer={l}>
              {i < 2 && <div className={"medal-link" + (step > i ? " done" : "") + (running && step === i ? " flow" : "")} />}
              <div className="medal-core">
                <span className="medal-badge"><Icon name={l === "bronze" ? "database" : l === "silver" ? "layers" : "chart"} size={20} /></span>
              </div>
              <div className="medal-name">{l === "bronze" ? "Bronze" : l === "silver" ? "Silver" : "Gold"}</div>
              <div className="medal-count">{counts ? `${fmtNum(counts[l])} rows` : "—"}</div>
            </div>
          ))}
        </div>
        {running && <div className="progress" style={{ marginTop: 12 }}><div style={{ width: `${(step + 1) * 33}%` }} /></div>}
      </div>
      {result && (
        <div className="two-col section-gap">
          <div className="card" style={{ textAlign: "center" }}>
            <div className="card-title" style={{ textAlign: "left" }}>Data quality</div>
            <div className="card-sub" style={{ textAlign: "left" }}>{fmtNum(result.deduped)} duplicate rows removed in silver</div>
            <ScoreGauge score={result.quality.score} />
            <div className="row" style={{ justifyContent: "center", gap: 18, fontSize: 12, color: "var(--text-dim)" }}>
              <span>Nulls: <b style={{ color: "var(--text)" }}>{result.quality.null_pct}%</b></span>
              <span>Duplicates: <b style={{ color: "var(--text)" }}>{result.quality.dup_pct}%</b></span>
              <span>Time: <b style={{ color: "var(--text)" }}>{result.seconds}s</b></span>
            </div>
          </div>
          <div className="card">
            <div className="card-title">Validation checks</div>
            <div className="card-sub">Automatic checks run on every pipeline</div>
            {result.validations.map((v: any, i: number) => (
              <div key={i} className="check-row">
                <div className={"check-icon " + v.status}>{v.status === "pass" ? "✓" : v.status === "warn" ? "!" : "✕"}</div>
                <div>
                  <div style={{ fontSize: 13, fontWeight: 600 }}>{v.check}</div>
                  <div style={{ fontSize: 11.5, color: "var(--text-faint)", marginTop: 2 }}>{v.detail}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
      <div className="card section-gap">
        <div className="row-between" style={{ marginBottom: 12 }}>
          <div>
            <div className="card-title">Pipeline monitoring</div>
            <div className="card-sub">Health of every dataset pipeline — freshness, duration and quality, refreshed live every 60s</div>
          </div>
          <span className="pill grad"><span className="spin"><Icon name="loader" size={12} /></span> live · {String((mon || {}).generated_at || "").slice(11, 19)}</span>
        </div>
        <div className="health-stats">
          <div className="h-stat"><Icon name="layers" size={15} /><div><b>{(mon?.kpis?.pipelines) ?? "—"}</b><div className="h-sub">pipelines</div></div></div>
          <div className="h-stat"><Icon name="play" size={15} /><div><b>{(mon?.kpis?.runs_24h) ?? "—"}</b><div className="h-sub">runs · 24h</div></div></div>
          <div className="h-stat"><Icon name="clock" size={15} /><div><b>{(mon?.kpis?.avg_seconds ?? "—")}s</b><div className="h-sub">avg duration</div></div></div>
          <div className="h-stat"><Icon name="check" size={15} /><div><b style={{ color: (mon?.kpis?.alerts || 0) > 0 ? "var(--bad)" : undefined }}>{(mon?.kpis?.alerts) ?? "—"}</b><div className="h-sub">need attention</div></div></div>
        </div>
        <div style={{ marginTop: 14 }}>
          {(((mon || {}).pipelines) || []).map((p: any, k: number) => (
            <div key={p.dataset_id} className="mon-row enter" style={{ animationDelay: `${k * 50}ms` }}>
              <span className={"p-dot " + p.status} />
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="row" style={{ gap: 8 }}>
                  <b style={{ fontSize: 13 }}>{p.dataset}</b>
                  <span className={"pill " + (p.status === "healthy" ? "good" : p.status === "never" ? "bad" : "warn")}>{p.status}{p.why ? " · " + p.why : ""}</span>
                </div>
                <div style={{ fontSize: 11, color: "var(--text-faint)", marginTop: 2 }}>
                  {p.last_run ? `last run ${String(p.last_run).slice(0, 16).replace("T", " ")} · ${p.seconds}s (avg ${p.avg_seconds}s) · quality ${p.last_quality ?? "—"}/100 · ${p.runs} runs` : "never run"}
                </div>
              </div>
              <div className="spark">
                {(p.quality_trend || []).map((q: number, k: number) => (
                  <span key={k} className={"spark-bar " + (q >= 85 ? "g" : q >= 60 ? "w" : "b")} style={{ height: Math.max(4, Math.min(20, q / 5)) }} title={String(q)} />
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
      <div className="card section-gap">
        <div className="row-between">
          <div>
            <div className="card-title">Pipeline history</div>
            <div className="card-sub">Last {runs.length} runs across all datasets — expand for the full execution log</div>
          </div>
          {runs.length > 0 && <span className="pill neutral">{runs.length} runs · click columns to sort</span>}
        </div>
        {runs.length === 0 ? (
          <div className="empty"><div className="em-icon"><Icon name="clock" size={38} /></div>No pipeline runs yet</div>
        ) : (
          <DataTable sortKey="at" rows={runs.map((r: any) => ({ ...r, score: r.quality.score, when: String(r.at).replace("T", " ").slice(0, 16) }))} rowKey="run_id" cols={[
            { key: "run_id", label: "Run", align: "left" },
            { key: "dataset", label: "Dataset", align: "left", fmt: (v: any) => <b>{humanize(v)}</b> },
            { key: "score", label: "Quality", fmt: (v: any) => <span className={"pill sm " + (v >= 85 ? "good" : v >= 60 ? "warn" : "bad")}>{v}/100</span> },
            { key: "brz", label: "Bronze", fmt: (v: any, r: any) => fmtNum(r.layers.bronze) },
            { key: "slv", label: "Silver", fmt: (v: any, r: any) => fmtNum(r.layers.silver) },
            { key: "gld", label: "Gold", fmt: (v: any, r: any) => fmtNum(r.layers.gold) },
            { key: "seconds", label: "Duration", fmt: (v: any) => v + "s" },
            { key: "when", label: "When", align: "left" },
          ]} />
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- analytics

function monthKey(v: any): string {
  const d = new Date(v);
  return isNaN(d.getTime()) ? String(v) : d.toISOString().slice(0, 7);
}

function BusinessMetricsView(props: ViewProps) {
  const [ds, setDs] = useState("");
  useEffect(() => { if (props.initialDs) setDs(props.initialDs); }, [props.initialDs]);
  useEffect(() => { if (!ds && props.datasets.length) setDs(props.datasets[0].id); }, [props.datasets]);
  const [layer, setLayer] = useState("");
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [anom, setAnom] = useState<any>(null);
  const [dict, setDict] = useState<any>(null);
  const [goals, setGoals] = useState<any[]>([]);
  const [goalMetric, setGoalMetric] = useState("");
  const [goalTarget, setGoalTarget] = useState("");

  useEffect(() => {
    if (!ds) { setData(null); return; }
    setLoading(true);
    api(`/api/data/${ds}?layer=${layer}`).then((r) => { setData(r); setLoading(false); }).catch((e: any) => { props.toast(e.message, "error"); setLoading(false); });
  }, [ds, layer]);

  useEffect(() => {
    if (!ds) { setAnom(null); setDict(null); return; }
    api(`/api/anomalies/${ds}`).then(setAnom).catch(() => {});
    api(`/api/data/${ds}/dictionary`).then(setDict).catch(() => {});
    api("/api/goals").then((r) => setGoals(r.goals || [])).catch(() => {});
  }, [ds]);

  useEffect(() => {
    if (data && data.columns && !goalMetric) { const nums: Col[] = (data.columns || []).filter(isNum); if (nums.length) setGoalMetric(nums[0].name); }
  }, [data, goalMetric]);

  if (props.datasets.length === 0) return <EmptyDatasets />;
  const meta = props.datasets.find((d) => d.id === ds);

  let kpis: { label: string; value: number; unit?: string; text?: string }[] = [];
  let trend: { x: string[]; values: number[]; label: string } | null = null;
  let breakdown: { labels: string[]; values: number[]; label: string } | null = null;

  if (data && data.rows && data.rows.length) {
    const cols: Col[] = data.columns;
    const rows: Row[] = data.rows;
    const dim = pickDimensions(cols, rows);
    const yName = dim.yCol ? dim.yCol.name : null;
    const sum = (f: (r: Row) => boolean) => rows.filter(f).reduce((a, r) => a + (Number(r[yName!]) || 0), 0);
    kpis = [
      { label: "Records", value: rows.length },
      ...(yName ? [{ label: `Total ${humanize(yName)}`, value: sum(() => true) }] : [{ label: "Columns", value: cols.length }]),
      ...(yName ? [{ label: `Average ${humanize(yName)}`, value: sum(() => true) / Math.max(rows.length, 1) }] : []),
    ];
    if (dim.group) {
      const gName = dim.group.name;
      const groups: Record<string, number> = {};
      rows.forEach((r) => { const k = String(r[gName]); groups[k] = (groups[k] || 0) + (yName ? Number(r[yName]) || 0 : 1); });
      const top = Object.entries(groups).sort((a, b) => b[1] - a[1]);
      if (top.length) kpis.push({ label: `Top ${humanize(gName)}`, value: top[0][1], text: top[0][0] });
      breakdown = { labels: top.slice(0, 12).map((t) => t[0]), values: top.slice(0, 12).map((t) => t[1]), label: yName ? `Total ${humanize(yName)} by ${humanize(gName)}` : `Records by ${humanize(gName)}` };
    }
    if (dim.timeCol && yName) {
      const tName = dim.timeCol.name;
      const series: Record<string, number> = {};
      const order: string[] = [];
      rows.forEach((r) => { const k = monthKey(r[tName]); if (!series[k]) { series[k] = 0; order.push(k); } series[k] += Number(r[yName]) || 0; });
      const sorted = order.sort();
      trend = { x: sorted, values: sorted.map((k) => series[k]), label: `${humanize(yName)} over time` };
    }
  }

  return (
    <div className="stagger">
      <div className="card">
        <div className="row-between">
          <div style={{ flex: 1, minWidth: 260, maxWidth: 420 }}><DatasetPicker datasets={props.datasets} value={ds} onChange={setDs} /></div>
          <div style={{ minWidth: 170, maxWidth: 260 }}>
            <label className="fld">Layer</label>
            <select className="fld" value={layer} onChange={(e: any) => setLayer(e.target.value)} disabled={!meta || meta.layers.length === 1}>
              {(meta ? meta.layers : ["bronze"]).map((l) => <option key={l} value={l}>{l}</option>)}
            </select>
          </div>
        </div>
      </div>
      {loading && <div className="kpi-grid section-gap">{[0, 1, 2, 3].map((i) => <div key={i} className="card"><div className="skeleton" style={{ height: 14, width: "40%" }} /><div className="skeleton" style={{ height: 34, width: "70%", marginTop: 12 }} /></div>)}</div>}
      {data && !loading && (
        <React.Fragment>
          <div className="kpi-grid section-gap">
            {kpis.map((k, i) => (
              <div key={i} className="card">
                <div className="kpi-label">{k.label}</div>
                <div className="kpi-value">{k.text ? k.text.slice(0, 16) : <AnimatedNumber value={k.value} unit={k.unit} />}</div>
                {k.text && <div className="kpi-trend">{fmtNum(k.value)}</div>}
              </div>
            ))}
          </div>
          <div className="two-col section-gap">
            <div className="card">
              <div className="card-title">{trend ? trend.label : "Trend"}</div>
              <div className="card-sub">{trend ? "Monthly totals from the current layer" : "No time column found in this data"}</div>
              {trend ? <LineChart x={trend.x} series={[{ name: humanize(String(trend.label.split(" over")[0])), values: trend.values }]} /> : <div className="empty"><div className="em-icon"><Icon name="chart" size={38} /></div>Add a date or time column to see trends</div>}
            </div>
            <div className="card">
              <div className="card-title">{breakdown ? breakdown.label : "Breakdown"}</div>
              <div className="card-sub">{breakdown ? (breakdown.labels.length <= 5 ? "Share of the total" : "Top groups") : "—"}</div>
              {breakdown && (breakdown.labels.length <= 5
                ? <DonutChart labels={breakdown.labels} values={breakdown.values} />
                : <BarChart data={breakdown.labels.map((l, i) => ({ label: l, value: breakdown!.values[i] }))} />)}
            </div>
          </div>
        </React.Fragment>
      )}
      {data && !loading && anom && anom.anomalies && anom.anomalies.length > 0 && (
        <div className="card section-gap">
          <div className="card-title">Anomaly watch</div>
          <div className="card-sub">Statistical outliers (z ≥ 2) detected in {humanize(anom.dataset)}</div>
          <div className="anom-list">
            {anom.anomalies.map((a: any, i: number) => (
              <div key={i} className="anom-row">
                <span className={"pill " + (a.severity === "high" ? "bad" : "warn")}>{a.severity === "high" ? "High" : "Medium"}</span>
                <span style={{ fontWeight: 600 }}>{String(a.label).slice(0, 24)}</span>
                <span style={{ color: "var(--text-dim)" }}>{humanize(a.metric)} = <b style={{ color: "var(--text)" }}>{fmtNum(a.value)}</b> vs expected <b style={{ color: "var(--text)" }}>{fmtNum(a.expected)}</b></span>
                <span className="num" style={{ marginLeft: "auto", color: "var(--text-faint)", fontSize: 11.5 }}>z = {a.z}</span>
              </div>
            ))}
          </div>
        </div>
      )}
      {data && !loading && (data.columns || []).filter(isNum).length > 0 && (
        <div className="card section-gap">
          <div className="card-title">Goal tracking</div>
          <div className="card-sub">Set a target for any metric and watch progress against it</div>
          <div className="row" style={{ marginTop: 12 }}>
            <select className="fld" value={goalMetric} onChange={(e: any) => setGoalMetric(e.target.value)} style={{ maxWidth: 240 }}>
              {(data.columns || []).filter(isNum).map((c: Col) => <option key={c.name} value={c.name}>{humanize(c.name)}</option>)}
            </select>
            <input className="fld" style={{ maxWidth: 200 }} type="number" placeholder="Target value" value={goalTarget} onChange={(e: any) => setGoalTarget(e.target.value)} />
            <button className="btn primary" disabled={!goalMetric || !goalTarget} onClick={async () => {
              try { const r = await post("/api/goals", { dataset_id: ds, metric: goalMetric, target: Number(goalTarget) }); setGoals(r.goals || []); setGoalTarget(""); props.toast("Goal saved", "success"); }
              catch (e: any) { props.toast(e.message, "error"); }
            }}>Set goal</button>
          </div>
          {(() => {
            const cur = goalMetric ? (data.rows || []).reduce((a: number, r: Row) => a + (Number(r[goalMetric]) || 0), 0) : 0;
            const g = goals.find((x) => x.dataset_id === ds && x.metric === goalMetric);
            if (!g) return <div style={{ marginTop: 12, fontSize: 12, color: "var(--text-faint)" }}>No goal set for {humanize(goalMetric)} yet — current total is {fmtNum(cur)}.</div>;
            const pct = g.target ? (cur / g.target) * 100 : 0;
            const done = pct >= 100;
            return (
              <div style={{ marginTop: 14 }}>
                <div className="row-between" style={{ fontSize: 12.5, marginBottom: 6 }}>
                  <span>{humanize(goalMetric)}: <b>{fmtNum(cur)}</b> of <b>{fmtNum(g.target)}</b></span>
                  <span className={"pill " + (done ? "good" : pct >= 50 ? "warn" : "bad")}>{pct.toFixed(0)}% of goal</span>
                </div>
                <div className="prog"><div className={"prog-fill" + (done ? " good" : "")} style={{ width: Math.min(pct, 100) + "%" }} /></div>
                <button className="btn sm ghost" style={{ marginTop: 10 }} onClick={async () => {
                  try { const r = await api(`/api/goals/${ds}/${encodeURIComponent(goalMetric)}`, { method: "DELETE" }); setGoals(r.goals || []); }
                  catch (e: any) { props.toast(e.message, "error"); }
                }}>Remove goal</button>
              </div>
            );
          })()}
        </div>
      )}
      {data && !loading && dict && dict.columns && dict.columns.length > 0 && (
        <div className="card section-gap">
          <div className="card-title">Data dictionary</div>
          <div className="card-sub">{dict.rows ? fmtNum(dict.rows) : "—"} rows · {dict.layer} layer · auto-profiled with AI business descriptions</div>
          <div style={{ overflowX: "auto" }}>
            <table className="tbl">
              <thead><tr><th>Column</th><th>Type</th><th className="num">Nulls</th><th className="num">Distinct</th><th>Description</th></tr></thead>
              <tbody>
                {dict.columns.map((c: any, i: number) => (
                  <tr key={i} className="enter" style={{ animationDelay: `${Math.min(i, 20) * 25}ms` }}>
                    <td style={{ fontWeight: 600 }}>{humanize(c.name)}</td>
                    <td style={{ color: "var(--text-faint)", fontSize: 11.5 }}>{c.type}</td>
                    <td className="num">{c.nulls_pct}%</td>
                    <td className="num">{fmtNum(c.distinct)}</td>
                    <td style={{ fontSize: 12.5, color: "var(--text-dim)" }}>{c.description || (c.min != null ? `range ${fmtNum(c.min)} – ${fmtNum(c.max)}` : "—")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {!data && !loading && <div className="empty section-gap card"><div className="em-icon"><Icon name="trend" size={38} /></div>Choose a dataset above to see KPIs, trends and breakdowns</div>}
    </div>
  );
}

// ---------------------------------------------------------------- predict

function PredictView(props: ViewProps) {
  const [ds, setDs] = useState("");
  useEffect(() => { if (!ds && props.datasets.length) setDs(props.datasets[0].id); }, [props.datasets]);
  const [horizon, setHorizon] = useState(14);
  const [fc, setFc] = useState<any>(null);
  const [acc, setAcc] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  const autoTried = useRef("");
  const forecast = async (auto = false) => {
    if (!ds) return;
    setLoading(true);
    try { setFc(await post("/api/predict/forecast", { dataset_id: ds, horizon })); api(`/api/predict/accuracy/${ds}`).then(setAcc).catch(() => {}); }
    catch (e: any) { if (!auto) props.toast(e.message, "error"); setFc(null); }
    setLoading(false);
  };
  useEffect(() => {
    if (ds && autoTried.current !== ds && props.canRunPipeline) { autoTried.current = ds; forecast(true); }
  }, [ds]);

  if (props.datasets.length === 0) return <EmptyDatasets />;
  return (
    <div className="stagger">
      <div className="card">
        <div className="row-between">
          <div style={{ flex: 1, minWidth: 260, maxWidth: 420 }}><DatasetPicker datasets={props.datasets} value={ds} onChange={setDs} /></div>
          <button className="btn primary" disabled={!ds || loading || !props.canRunPipeline} onClick={() => forecast()}>{loading ? <span className="spin"><Icon name="loader" size={13} /></span> : <Icon name="chart" size={13} />} {loading ? "Forecasting…" : "Forecast"}</button>
        </div>
        <label className="fld">Forecast horizon — next {horizon} {fc ? fc.freq + "s" : "periods"}</label>
        <input className="slider" type="range" min={3} max={60} value={horizon} onChange={(e: any) => setHorizon(Number(e.target.value))} style={{ marginTop: 8 }} />
      </div>
      {loading && <div className="card section-gap"><div className="skeleton" style={{ height: 260 }} /></div>}
      {fc && !loading && (
        <React.Fragment>
          <div className="card section-gap">
            <div className="card-title">{humanize(fc.target)} — forecast vs history</div>
            <div className="card-sub">Solid line: actual · dashed line + shaded band: forecast with 95% confidence</div>
            <LineChart
              x={[...fc.history.x, ...fc.forecast.x]}
              series={[
                {
                  name: humanize(fc.target),
                  values: [...fc.history.y, ...Array(fc.forecast.y.length - 1).fill(null), fc.forecast.y[0]],
                  area: { lo: fc.forecast.lo, hi: fc.forecast.hi },
                },
                { name: "Forecast", values: [...Array(fc.history.y.length - 1).fill(null), fc.history.y[fc.history.y.length - 1], ...fc.forecast.y] },
              ]}
            />
          </div>
          <div className="kpi-grid section-gap">
            <div className="card"><div className="kpi-label">Model</div><div className="kpi-value" style={{ fontSize: 21 }}>{fc.model}</div><div className="kpi-trend">trained on {fc.points} points</div></div>
            <div className="card"><div className="kpi-label">Fit (R²)</div><div className="kpi-value"><AnimatedNumber value={fc.r2} decimals={2} /></div><div className="kpi-trend">how well the trend explains the data</div></div>
            <div className="card"><div className="kpi-label">Next period</div><div className="kpi-value"><AnimatedNumber value={fc.forecast.y[0]} /></div><div className="kpi-trend">range {fmtNum(fc.forecast.lo[0])} – {fmtNum(fc.forecast.hi[0])}</div></div>
            <div className="card"><div className="kpi-label">Direction</div><div className="kpi-value" style={{ fontSize: 21 }}>{fc.forecast.y[fc.forecast.y.length - 1] >= fc.history.y[fc.history.y.length - 1] ? "↗ Rising" : "↘ Falling"}</div><div className="kpi-trend">over the horizon</div></div>
          </div>
          {acc && (
            <div className="card section-gap">
              <div className="card-title">Forecast accuracy tracking</div>
              <div className="card-sub">Past forecasts are scored automatically against actuals as new data arrives</div>
              {acc.mape != null ? (
                <div className="row" style={{ gap: 26, alignItems: "center", marginTop: 10 }}>
                  <div>
                    <div className="kpi-value" style={{ fontSize: 26 }}>{(100 - acc.mape).toFixed(1)}%</div>
                    <div className="kpi-trend">average accuracy · {acc.matched} forecast points matched</div>
                  </div>
                  <div style={{ flex: 1 }}><div className="prog"><div className="prog-fill" style={{ width: Math.max(100 - acc.mape, 2) + "%" }} /></div></div>
                </div>
              ) : (
                <div style={{ marginTop: 10, fontSize: 12.5, color: "var(--text-dim)" }}>
                  {(acc.history || []).length} forecast{(acc.history || []).length === 1 ? "" : "s"} on record — accuracy scores appear once forecasted periods have actual data.
                </div>
              )}
              {(acc.history || []).length > 0 && (
                <table className="tbl" style={{ marginTop: 12 }}>
                  <thead><tr><th>Forecast at</th><th>Target</th><th className="num">Horizon</th><th className="num">Matched</th><th className="num">MAPE</th></tr></thead>
                  <tbody>
                    {acc.history.map((h: any, i: number) => (
                      <tr key={i}>
                        <td style={{ color: "var(--text-faint)", fontSize: 11.5 }}>{String(h.at).replace("T", " ").slice(0, 16)}</td>
                        <td>{humanize(h.target)}</td>
                        <td className="num">{h.horizon}</td>
                        <td className="num">{h.matched}</td>
                        <td className="num">{h.mape != null ? h.mape + "%" : "pending"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </React.Fragment>
      )}
      {!fc && !loading && <div className="empty section-gap card"><div className="em-icon"><Icon name="chart" size={38} /></div>Pick a dataset and press Forecast — the model projects the most variable metric</div>}
    </div>
  );
}

// ---------------------------------------------------------------- AI

function SalesView(props: ViewProps) {
  const [data, setData] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [rank, setRank] = useState<"rev" | "up" | "down">("rev");
  const [store360, setStore360] = useState("");
  const load = (fresh = false) => {
    setBusy(true);
    api(`/api/sales/insights${fresh ? "?fresh=1" : ""}`).then((r: any) => { setData(r); setBusy(false); })
      .catch((e: any) => { props.toast(e.message, "error"); setBusy(false); });
  };
  useEffect(() => { load(); }, []);
  useEffect(() => { if (props.dataV) load(true); }, [props.dataV]);
  const prods: any[] = (data && data.top_products) || [];
  const ranked: any[] = rank === "rev" ? prods.slice(0, 10)
    : rank === "up" ? prods.slice().sort((a: any, b: any) => (b.growth || 0) - (a.growth || 0)).slice(0, 10)
    : prods.slice().sort((a: any, b: any) => (a.growth || 0) - (b.growth || 0)).slice(0, 10);
  const cats: any[] = (data && data.category_mix) || [];
  const stores: any[] = (data && data.top_stores) || [];
  return (
    <div className="stagger">
      <div className="card br-hero">
        <div className="br-hero-glow" />
        <div className="row-between br-hero-row">
          <div className="row" style={{ gap: 16 }}>
            <div className="br-hero-badge"><Icon name="trend" size={17} /></div>
            <div>
              <div className="br-hero-kicker">GROWTH ENGINE</div>
              <div className="br-hero-title">Sales Intelligence</div>
              <div className="br-hero-sub">Every transaction across all stores — what is selling, what is growing, and what promos actually pay</div>
            </div>
          </div>
          <div className="row" style={{ gap: 8 }}>
            {data && <span className="pill neutral">{data.orders ? fmtNum(data.orders) : 0} orders</span>}
            <button className="btn sm ghost" disabled={busy} onClick={() => load(true)}>
              {busy ? <span className="spin"><Icon name="loader" size={13} /></span> : <Icon name="play" size={13} />} Refresh
            </button>
          </div>
        </div>
        {data && (
          <div className="br-hero-strip">
            <div className="br-stat"><span>REVENUE — ALL SALES</span><b>{fmtNum(data.total_revenue)}</b></div>
            <div className="br-stat"><span>MONTH-ON-MONTH</span><b className={data.mom_growth >= 0 ? "br-good" : "br-risky"}>{data.mom_growth >= 0 ? "+" : ""}{data.mom_growth.toFixed(1)}%</b></div>
            <div className="br-stat"><span>AVG ORDER VALUE</span><b>{fmtNum(data.avg_order_value)}</b></div>
            <div className="br-stat"><span>PROMO LIFT</span><b className="br-good">+{data.promo_lift.toFixed(0)}%</b></div>      </div>
        )}
      </div>

      {busy && !data && (
        <div className="card section-gap"><div className="row" style={{ gap: 14 }}>
          <span className="spin"><Icon name="loader" size={22} /></span>
          <div><div className="card-title" style={{ marginBottom: 2 }}>Scanning every sale</div>
          <div className="card-sub">24 months of transactions across all stores and products</div></div>
        </div></div>
      )}

      {data && (
        <React.Fragment>
          <div className="card section-gap">
            <div className="card-title">Revenue trend — {data.monthly.length} months</div>
            <div className="card-sub">All stores combined · festival seasonality visible in Nov–Dec</div>
            <LineChart x={data.monthly.map((m: any) => m.month)} series={[{ name: "Revenue", values: data.monthly.map((m: any) => m.revenue) }]} height={230} />
          </div>
          <div className="two-col section-gap">
            <div className="card">
              <div className="row-between" style={{ marginBottom: 10 }}>
                <div className="card-title" style={{ marginBottom: 0 }}>Product rankings — last 90 days</div>
                <div className="seg-chips">
                  <button className={"seg-chip" + (rank === "rev" ? " on" : "")} onClick={() => setRank("rev")}>Top revenue</button>
                  <button className={"seg-chip" + (rank === "up" ? " on" : "")} onClick={() => setRank("up")}>Fastest growing</button>
                  <button className={"seg-chip" + (rank === "down" ? " on" : "")} onClick={() => setRank("down")}>Declining</button>
                </div>
              </div>
              <DataTable sortKey="revenue" rowKey="product_name" rows={ranked} cols={[
                { key: "product_name", label: "Product", align: "left" },
                { key: "category", label: "Category", align: "left" },
                { key: "revenue", label: "Revenue (90d)", fmt: (v: any) => <b>{fmtNum(v)}</b> },
                { key: "growth", label: "Growth", fmt: (v: any) => <span className={"pill sm " + ((v || 0) >= 0 ? "good" : "bad")}>{(v || 0) >= 0 ? "+" : ""}{(v || 0).toFixed(1)}%</span> },
              ]} />
              <div className="card-sub" style={{ marginTop: 8 }}>Click any column to sort · use the toggles above to change the ranking</div>
            </div>
            <div className="card">
              <div className="card-title">Revenue by category</div>
              <DonutChart labels={cats.map((c: any) => c.category)} values={cats.map((c: any) => c.revenue)} />
              {cats.some((c: any) => c.growth !== undefined) && (
                <div className="cat-momo">
                  <div className="cat-momo-title">Momentum - last 90 days · top riser per category</div>
                  {cats.map((c: any) => (
                    <div className="cat-momo-row" key={c.category}>
                      <div className="cat-momo-main">
                        <b>{c.category}</b>
                        <i>{c.riser ? "Top riser: " + c.riser + " (" + (Number(c.riser_growth || 0) >= 0 ? "+" : "") + Number(c.riser_growth || 0).toFixed(0) + "%)" : "No rising product detected"}</i>
                      </div>
                      <span className={"pill sm " + ((c.growth || 0) >= 0 ? "good" : "bad")}>{(c.growth || 0) >= 0 ? "+" : ""}{Number(c.growth || 0).toFixed(1)}%</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
          <div className="card section-gap">
            <div className="card-title">Store leaderboard — 90-day revenue and growth</div>
            <DataTable sortKey="revenue" rowKey="store_id" rows={stores} onRowClick={(r: any) => setStore360(r.store_id)} cols={[
              { key: "store_id", label: "Store", align: "left", fmt: (v: any) => <b>{v}</b> },
              { key: "city", label: "City", align: "left" },
              { key: "revenue", label: "Revenue (90d)", fmt: (v: any) => <b>{fmtNum(v)}</b> },
              { key: "growth", label: "Growth", fmt: (v: any) => <span className={"pill sm " + (v >= 0 ? "good" : "bad")}>{v >= 0 ? "+" : ""}{v.toFixed(1)}%</span> },
            ]} />
          </div>
        </React.Fragment>
      )}
      {store360 && <Store360Modal storeId={store360} onClose={() => setStore360("")} />}
    </div>
  );
}

function CrmView(props: ViewProps) {
  const [data, setData] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [q, setQ] = useState("");
  const [segf, setSegf] = useState("All");
  const [open, setOpen] = useState("");
  const load = (fresh = false) => {
    setBusy(true);
    api(`/api/crm/insights${fresh ? "?fresh=1" : ""}`).then((r: any) => { setData(r); setBusy(false); })
      .catch((e: any) => { props.toast(e.message, "error"); setBusy(false); });
  };
  useEffect(() => { load(); }, []);
  useEffect(() => { if (props.dataV) load(true); }, [props.dataV]);
  const segs: any[] = (data && data.segments) || [];
  const churn: any[] = (data && data.churn_watch) || [];
  const all: any[] = (data && data.customers_lite) || [];
  const shown = all.filter((c: any) =>
    (segf === "All" || c.segment === segf) &&
    (!q.trim() || (c.name + " " + c.city + " " + c.customer_id).toLowerCase().includes(q.trim().toLowerCase())));
  return (
    <div className="stagger">
      <div className="card br-hero">
        <div className="br-hero-glow" />
        <div className="row-between br-hero-row">
          <div className="row" style={{ gap: 16 }}>
            <div className="br-hero-badge"><Icon name="sun" size={17} /></div>
            <div>
              <div className="br-hero-kicker">CUSTOMER INTELLIGENCE</div>
              <div className="br-hero-title">CRM Intelligence</div>
              <div className="br-hero-sub">Every customer, every ticket, every rupee of spend — segments, loyalty and churn risk, joined to live sales</div>
            </div>
          </div>
          <div className="row" style={{ gap: 8 }}>
            {data && <span className="pill neutral">{fmtNum(data.customers)} customers</span>}
            <button className="btn sm ghost" disabled={busy} onClick={() => load(true)}>
              {busy ? <span className="spin"><Icon name="loader" size={13} /></span> : <Icon name="play" size={13} />} Refresh
            </button>
          </div>
        </div>
        {data && (
          <div className="br-hero-strip">
            <div className="br-stat"><span>CUSTOMER REVENUE</span><b>{fmtNum(data.total_revenue)}</b></div>
            <div className="br-stat"><span>NPS</span><b className={data.nps >= 0 ? "br-good" : "br-risky"}>{data.nps}</b></div>
            <div className="br-stat"><span>CHURN SAVE VALUE</span><b className="br-risky">{fmtNum(data.churn_save_value)}</b></div>
            <div className="br-stat"><span>OPEN TICKETS</span><b>{fmtNum(data.open_tickets)}</b></div>      </div>
        )}
      </div>

      {busy && !data && (
        <div className="card section-gap"><div className="row" style={{ gap: 14 }}>
          <span className="spin"><Icon name="loader" size={22} /></span>
          <div><div className="card-title" style={{ marginBottom: 2 }}>Reading the customer base</div>
          <div className="card-sub">Joining 3,000 customer profiles with every transaction</div></div>
        </div></div>
      )}

      {data && (
        <React.Fragment>
          <div className="two-col section-gap">
            <div className="card">
              <div className="card-title">Revenue by segment</div>
              <DonutChart labels={segs.map((x: any) => x.segment)} values={segs.map((x: any) => x.revenue)} />
            </div>
            <div className="card">
              <div className="card-title">Segment health</div>
              <div className="br-grid" style={{ gridTemplateColumns: "1fr" }}>
                {segs.map((x: any) => (
                  <div className="row-between" key={x.segment} style={{ padding: "6px 0" }}>
                    <div className="row" style={{ gap: 10 }}><b style={{ minWidth: 74 }}>{x.segment}</b>
                      <span className="pill sm neutral">{fmtNum(x.customers)} customers</span></div>
                    <div className="row" style={{ gap: 12 }}>
                      <span style={{ fontSize: 12, opacity: 0.7 }}>NPS-s {x.avg_nps.toFixed(1)}</span>
                      <b>{x.share.toFixed(0)}% of revenue</b>
                    </div>
                  </div>
                ))}
              </div>
              <div className="card-sub" style={{ marginTop: 10 }}>Support load: {fmtNum(data.open_tickets)} open tickets · avg resolution {data.avg_resolution_hrs.toFixed(0)}h</div>
            </div>
          </div>
          <div className="two-col section-gap">
            <div className="card">
              <div className="row-between" style={{ marginBottom: 10 }}>
                <div className="card-title" style={{ marginBottom: 0 }}>Customer directory — top {all.length} by revenue</div>
                <div className="srch" style={{ width: 190 }}><Icon name="search" size={13} />
                  <input placeholder="Search name, city, ID…" value={q} onChange={(e: any) => setQ(e.target.value)} /></div>
              </div>
              <div className="seg-chips" style={{ marginBottom: 8 }}>
                {["All", "VIP", "Loyal", "Regular", "New", "At-Risk"].map((sg) => (
                  <button key={sg} className={"seg-chip" + (segf === sg ? " on" : "")} onClick={() => setSegf(sg)}>{sg}</button>
                ))}
              </div>
              <DataTable maxH={440} rowKey="customer_id" rows={shown.slice(0, 80)} sortKey="revenue"
                onRowClick={(r: any) => setOpen(open === r.customer_id ? "" : r.customer_id)}
                empty={`No customers match "${q}" in ${segf}`} cols={[
                  { key: "name", label: "Customer", align: "left", fmt: (v: any, r: any) => <React.Fragment><b>{v}</b>{open === r.customer_id ? <div className="cust-detail" style={{ marginTop: 6 }}>
                    <div className="row" style={{ gap: 16, flexWrap: "wrap" }}>
                      <span>ID <b>{r.customer_id}</b></span>
                      <span>NPS <b>{r.nps_score}/10</b></span>
                      <span>Churn risk <b className={r.churn_risk >= 0.5 ? "br-risky" : "br-good"}>{(r.churn_risk * 100).toFixed(0)}%</b></span>
                      <span>Open tickets <b>{r.open_tickets}</b></span>
                    </div>
                  </div> : null}</React.Fragment> },
                  { key: "segment", label: "Segment", align: "left", fmt: (v: any) => <span className={"pill sm " + (v === "VIP" ? "good" : v === "At-Risk" ? "bad" : "neutral")}>{v}</span> },
                  { key: "city", label: "City", align: "left" },
                  { key: "orders", label: "Orders" },
                  { key: "nps_score", label: "NPS" },
                  { key: "churn_risk", label: "Churn", fmt: (v: any) => <span className={v >= 0.5 ? "br-risky" : ""}>{(v * 100).toFixed(0)}%</span> },
                  { key: "revenue", label: "Revenue", fmt: (v: any) => <b>{fmtNum(v)}</b> },
                ]} />
              <div className="card-sub" style={{ marginTop: 8 }}>Click any column to sort · click a customer row for their full profile · {shown.length} matching</div>
            </div>
            <div className="card">
              <div className="card-title">Churn watch — {churn.length} high-value customers drifting</div>
              <div className="card-sub">Revenue-weighted save value: <b className="br-risky">{fmtNum(data.churn_save_value)}</b> — a retention call costs a fraction of this</div>
              <div className="churn-list">
                {churn.map((c: any, i: number) => (
                  <div className="churn-row" key={c.customer_id || i}>
                    <div className="churn-rank">{i + 1}</div>
                    <div className="churn-main">
                      <b>{c.name}</b>
                      <i>{c.city} · {c.open_tickets || 0} open ticket{(c.open_tickets || 0) === 1 ? "" : "s"}</i>
                    </div>
                    <div className="churn-risk">
                      <div className="churn-bar"><i style={{ width: Math.min(100, Math.round((c.churn_risk || 0) * 100)) + "%" }} /></div>
                      <span>{((c.churn_risk || 0) * 100).toFixed(0)}%</span>
                    </div>
                    <div className="churn-rev"><span>AT RISK</span><b className="br-risky">{fmtNum(c.revenue)}</b></div>
                  </div>
                ))}
              </div>
              {churn.length > 3 && (() => {
                const tot = churn.reduce((a: number, c: any) => a + (c.revenue || 0), 0);
                const top3 = churn.slice(0, 3).reduce((a: number, c: any) => a + (c.revenue || 0), 0);
                return <div className="churn-foot">Calling the top 3 recovers <b>{fmtNum(top3)}</b> — {tot ? Math.round(top3 / tot * 100) : 0}% of the total save value. Start there.</div>;
              })()}
            </div>
          </div>
        </React.Fragment>
      )}
    </div>
  );
}

function FinanceView(props: ViewProps) {
  const [data, setData] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [store360, setStore360] = useState("");
  const load = (fresh = false) => {
    setBusy(true);
    api(`/api/finance/insights${fresh ? "?fresh=1" : ""}`).then((r: any) => { setData(r); setBusy(false); })
      .catch((e: any) => { props.toast(e.message, "error"); setBusy(false); });
  };
  useEffect(() => { load(); }, []);
  useEffect(() => { if (props.dataV) load(true); }, [props.dataV]);
  const pl: any[] = (data && data.pl_monthly) || [];
  const stores: any[] = (data && data.stores_all) || [];
  const cats: any[] = (data && data.categories) || [];
  const exb: any = (data && data.expense_breakdown) || {};
  const plWindow = pl.slice(-12);
  const plTot = (k: string) => plWindow.reduce((a: number, m: any) => a + (m[k] || 0), 0);
  const mLabel = (m: string) => { const [y, mo] = m.split("-"); return ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][parseInt(mo, 10) - 1] + " " + y.slice(2); };
  const plRow = (k: string, lab: string, cls?: string) => (
    <tr className={cls || ""}>
      <td>{lab}</td>
      {plWindow.map((m: any) => <td key={m.month} className={m[k] < 0 ? "neg" : ""}>{fmtNum(m[k])}</td>)}
      <td className={"total-col" + (plTot(k) < 0 ? " neg" : "")}>{fmtNum(plTot(k))}</td>
    </tr>
  );
  return (
    <div className="stagger">
      <div className="card br-hero">
        <div className="br-hero-glow" />
        <div className="row-between br-hero-row">
          <div className="row" style={{ gap: 16 }}>
            <div className="br-hero-badge"><Icon name="barchart" size={17} /></div>
            <div>
              <div className="br-hero-kicker">PROFIT &amp; LOSS</div>
              <div className="br-hero-title">Financial Intelligence</div>
              <div className="br-hero-sub">The complete P&amp;L — sales revenue, cost of goods and operating expenses rolled into net profit, by month, store and category</div>
            </div>
          </div>
          <div className="row" style={{ gap: 8 }}>
            {data && <span className="pill neutral">{pl.length} months</span>}
            <button className="btn sm ghost" disabled={busy} onClick={() => load(true)}>
              {busy ? <span className="spin"><Icon name="loader" size={13} /></span> : <Icon name="play" size={13} />} Refresh
            </button>
          </div>
        </div>
        {data && (
          <div className="br-hero-strip">
            <div className="br-stat"><span>REVENUE</span><b>{fmtNum(data.revenue)}</b></div>
            <div className="br-stat"><span>GROSS PROFIT</span><b>{fmtNum(data.gross_profit)} · {data.gross_margin.toFixed(1)}%</b></div>
            <div className="br-stat"><span>NET PROFIT</span><b className="br-good">{fmtNum(data.net_profit)}</b></div>
            <div className="br-stat"><span>NET MARGIN</span><b className={data.net_margin >= 0 ? "br-good" : "br-risky"}>{data.net_margin.toFixed(1)}%</b></div>      </div>
        )}
      </div>

      {busy && !data && (
        <div className="card section-gap"><div className="row" style={{ gap: 14 }}>
          <span className="spin"><Icon name="loader" size={22} /></span>
          <div><div className="card-title" style={{ marginBottom: 2 }}>Building the P&amp;L</div>
          <div className="card-sub">Revenue minus cost of goods minus operating expenses — across every month and store</div></div>
        </div></div>
      )}

      {data && (
        <React.Fragment>
          <div className="card section-gap">
            <div className="card-title">Monthly P&amp;L — revenue, gross profit, net profit</div>
            <LineChart x={pl.map((m: any) => m.month)} series={[
              { name: "Revenue", values: pl.map((m: any) => m.revenue) },
              { name: "Gross profit", values: pl.map((m: any) => m.gross_profit) },
              { name: "Net profit", values: pl.map((m: any) => m.net_profit) },
            ]} height={240} />
          </div>
          <div className="two-col section-gap">
            <div className="card">
              <div className="card-title">Store profitability — net profit</div>
              <div className="seg-chips" style={{ marginBottom: 10 }}>
                {stores.map((st: any) => (
                  <button key={st.store_id} className="seg-chip" onClick={() => setStore360(st.store_id)}>
                    {st.store_id} · {st.net_margin.toFixed(1)}%
                  </button>
                ))}
              </div>
              <RankedBars data={stores.map((st: any) => ({ label: st.store_id, value: st.net_profit }))} />
              <div className="card-sub" style={{ marginTop: 8 }}>Best: {stores[0].store_id} ({stores[0].net_margin.toFixed(1)}% margin) · Thinnest: {stores[stores.length - 1].store_id} ({stores[stores.length - 1].net_margin.toFixed(1)}%) · click any store for its full dossier</div>
            </div>
            <div className="card">
              <div className="card-title">Category economics — gross margin %</div>
              <div className="ins-list">
                {cats.map((c: any) => (
                  <div className="row-between" key={c.category} style={{ padding: "7px 0" }}>
                    <b>{c.category}</b>
                    <div className="row" style={{ gap: 12 }}>
                      <span style={{ fontSize: 12, opacity: 0.7 }}>{fmtNum(c.revenue)}</span>
                      <span className="pill sm good">{c.margin.toFixed(1)}%</span>
                    </div>
                  </div>
                ))}
              </div>
              <div className="card-sub" style={{ marginTop: 8 }}>Operating expenses across the network: {fmtNum(data.opex)} — rent, salaries, marketing, utilities</div>
              <div style={{ marginTop: 10 }}><DonutChart labels={Object.keys(exb).map(humanize)} values={Object.values(exb)} /></div>
            </div>
          </div>
          <div className="card section-gap">
            <div className="row-between" style={{ marginBottom: 8 }}>
              <div className="card-title" style={{ marginBottom: 0 }}>Income statement — last {plWindow.length} months</div>
              <span className="pill neutral">all figures in ₹</span>
            </div>
            <div className="pl2-wrap">
              <table className="pl2">
                <thead>
                  <tr>
                    <th>Line</th>
                    {plWindow.map((m: any) => <th key={m.month}>{mLabel(m.month)}</th>)}
                    <th className="total-col">Total</th>
                  </tr>
                </thead>
                <tbody>
                  {plRow("revenue", "Revenue")}
                  {plRow("cogs", "Cost of goods sold", "sub")}
                  {plRow("gross_profit", "Gross profit", "tot")}
                  {plRow("opex", "Operating expenses", "sub")}
                  {plRow("net_profit", "Net profit", "net")}
                </tbody>
              </table>
            </div>
            <div className="card-sub" style={{ marginTop: 8 }}>The complete P&amp;L — every rupee of revenue, cost and profit, by month · scroll horizontally · negative months in red</div>
          </div>
        </React.Fragment>
      )}
      {store360 && <Store360Modal storeId={store360} onClose={() => setStore360("")} />}
    </div>
  );
}

function fquery(sel: any, fresh?: boolean) {
  const p = new URLSearchParams();
  Object.entries(sel || {}).forEach(([k, v]) => { if (v) p.set(k, String(v)); });
  if (fresh) p.set("fresh", "1");
  const q = p.toString();
  return q ? "?" + q : "";
}

function FilterBar(props: { opts: any; sel: any; onSel: (s: any) => void; keys: string[] }) {
  const o: any = props.opts || {};
  const set = (k: string, v: string) => props.onSel({ ...props.sel, [k]: v || undefined });
  const active = Object.values(props.sel || {}).filter(Boolean).length;
  return (
    <div className="fbar">
      <span className="fbar-lab"><Icon name="sliders" size={12} /> FILTERS</span>
      {props.keys.includes("city") && (
        <select className="fbar-sel" value={(props.sel || {}).city || ""} onChange={(e: any) => set("city", e.target.value)}>
          <option value="">All cities</option>
          {(o.cities || []).map((c: string) => <option key={c} value={c}>{c}</option>)}
        </select>
      )}
      {props.keys.includes("category") && (
        <select className="fbar-sel" value={(props.sel || {}).category || ""} onChange={(e: any) => set("category", e.target.value)}>
          <option value="">All categories</option>
          {(o.categories || []).map((c: string) => <option key={c} value={c}>{c}</option>)}
        </select>
      )}
      {props.keys.includes("store_id") && (
        <select className="fbar-sel" value={(props.sel || {}).store_id || ""} onChange={(e: any) => set("store_id", e.target.value)}>
          <option value="">All stores</option>
          {(o.stores || []).map((t: any) => <option key={t.store_id} value={t.store_id}>{t.store_id} — {t.city}</option>)}
        </select>
      )}
      {active > 0 && <button className="btn sm ghost" onClick={() => props.onSel({})}>Reset</button>}
      {active > 0 && <span className="fbar-on">{active} active</span>}
    </div>
  );
}

function ModuleLinks(props: { nav?: (id: string) => void; title?: boolean }) {
  const [d, setD] = useState<any>({});
  useEffect(() => {
    api("/api/sales/insights").then((r: any) => setD((p: any) => ({ ...p, sales: r }))).catch(() => {});
    api("/api/crm/insights").then((r: any) => setD((p: any) => ({ ...p, crm: r }))).catch(() => {});
    api("/api/retail/inventory").then((r: any) => setD((p: any) => ({ ...p, inv: r }))).catch(() => {});
    api("/api/finance/insights").then((r: any) => setD((p: any) => ({ ...p, fin: r }))).catch(() => {});
  }, []);
  const tiles = [
    { id: "sales", icon: "trend", name: "Sales Intelligence", kpi: d.sales ? fmtNum(d.sales.total_revenue) + " revenue" : "…" },
    { id: "crm", icon: "sparkle", name: "Customer Intelligence", kpi: d.crm ? fmtNum(d.crm.customers) + " customers" : "…" },
    { id: "inventory", icon: "shield", name: "Inventory Intelligence", kpi: d.inv ? fmtNum(d.inv.urgent_count) + " urgent SKUs" : "…" },
    { id: "finance", icon: "chart", name: "Financial Intelligence", kpi: d.fin ? fmtNum(d.fin.net_profit) + " net profit" : "…" },
  ];
  return (
    <div className="card section-gap">
      {props.title !== false && <div className="card-title" style={{ marginBottom: 2 }}>Connected intelligence</div>}
      {props.title !== false && <div className="card-sub">Reads the same pipeline gold tables the four intelligence modules run on — click through to any of them</div>}
      <div className="xlink-row">
        {tiles.map((t: any) => (
          <button key={t.id} className="xlink" onClick={() => props.nav && props.nav(t.id)}>
            <span className="xlink-ic"><Icon name={t.icon} size={15} /></span>
            <span className="xlink-tx"><b>{t.kpi}</b><i>{t.name}</i></span>
            <span className="xlink-go"><Icon name="compass" size={13} /></span>
          </button>
        ))}
      </div>
    </div>
  );
}

function PartTabs(props: { tab: string; onTab: (t: string) => void; tabs: [string, string][] }) {
  return (
    <div className="part-tabs">
      {props.tabs.map(([id, label]: any) => (
        <button key={id} className={"part-tab" + (props.tab === id ? " on" : "")} onClick={() => props.onTab(id)}>{label}</button>
      ))}
    </div>
  );
}

function SignalFeed(props: { mod: string; nav?: (id: string) => void }) {
  const [d, setD] = useState<any>(null);
  useEffect(() => { prefetchActions(props.mod); api("/api/signals/" + props.mod).then(setD).catch(() => {}); }, [props.mod]);
  if (!d || !d.signals || !d.signals.length) return null;
  return (
    <div className="card section-gap">
      <div className="card-title" style={{ marginBottom: 2 }}>Cross-module signals</div>
      <div className="card-sub">Live relationships between this part and the rest of the platform \u2014 computed from the shared gold tables. Click a signal to open the connected part.</div>
      <div className="sig-list">
        {d.signals.map((sg: any, i: number) => (
          <button key={i} className={"sig-row" + (sg.tone === "bad" ? " risky" : "")} onClick={() => props.nav && props.nav(sg.link_to)}>
            <span className={"sig-kpi" + (sg.tone === "bad" ? " br-risky" : sg.tone === "good" ? " br-good" : "")}>{fmtNum(sg.value)}</span>
            <span className="sig-tx"><b>{sg.text}</b><i>{sg.sub}</i></span>
            <span className="sig-go"><Icon name="compass" size={13} /></span>
          </button>
        ))}
      </div>
    </div>
  );
}

function FlowMap(props: { nav?: (id: string) => void }) {
  const [f, setF] = useState<any>(null);
  useEffect(() => { api("/api/signals/flow").then(setF).catch(() => {}); }, []);
  if (!f || !f.flow || !f.flow.revenue) return null;
  const fl = f.flow;
  const pc = (x: number) => Math.max(0, Math.min(100, (x / fl.revenue) * 100));
  return (
    <div className="card section-gap">
      <div className="card-title" style={{ marginBottom: 2 }}>Where every rupee goes</div>
      <div className="card-sub">Revenue \u2192 cost \u2192 profit with cross-module risks annotated \u2014 the four parts are one money flow</div>
      <div className="flow-bar">
        <span className="flow-seg cogs" style={{ width: pc(fl.cogs) + "%" }} />
        <span className="flow-seg opex" style={{ width: pc(fl.opex) + "%" }} />
        <span className="flow-seg net" style={{ width: Math.max(pc(fl.net_profit), 1.5) + "%" }} />
      </div>
      <div className="flow-legend">
        <span><em className="dot cogs" />COGS {fmtNum(fl.cogs)} \u00b7 {pc(fl.cogs).toFixed(0)}%</span>
        <span><em className="dot opex" />Opex {fmtNum(fl.opex)} \u00b7 {pc(fl.opex).toFixed(0)}%</span>
        <span><em className="dot net" />Net {fmtNum(fl.net_profit)} \u00b7 {pc(fl.net_profit).toFixed(0)}%</span>
        <span className="flow-rev">Revenue {fmtNum(fl.revenue)}</span>
      </div>
      <div className="flow-notes">
        <button className="flow-note risky" onClick={() => props.nav && props.nav("inventory")}>
          <Icon name="shield" size={14} />
          <span>Inventory risk: <b>{fmtNum(fl.at_risk_value)}</b> of sales sit behind <b>{fl.urgent_count}</b> urgent SKUs</span>
        </button>
        <button className="flow-note risky" onClick={() => props.nav && props.nav("crm")}>
          <Icon name="sun" size={14} />
          <span>Customer risk: churn-watch buyers hold <b>{fmtNum(fl.churn_stake)}</b> of spend</span>
        </button>
        <button className="flow-note" onClick={() => props.nav && props.nav("sales")}>
          <Icon name="trend" size={14} />
          <span>Promotions move <b>{fl.promo_share.toFixed(0)}%</b> of revenue \u2014 lift with a margin cost</span>
        </button>
      </div>
    </div>
  );
}

const ACTION_CACHE: any = {};
function prefetchActions(mod: string) {
  if (!ACTION_CACHE[mod]) {
    ACTION_CACHE[mod] = api("/api/actions/" + mod).then((r: any) => { ACTION_CACHE[mod] = r; return r; }).catch(() => {});
  }
}

function ActionBoard(props: { mod: string; toast: (m: string, t?: string) => void }) {
  const [d, setD] = useState<any>({ pending: [], history: [] });
  const [busy, setBusy] = useState("");
  const load = () => { api("/api/actions/" + props.mod).then((r: any) => { ACTION_CACHE[props.mod] = r; setD(r); }).catch(() => {}); };
  useEffect(() => { const c = ACTION_CACHE[props.mod]; if (c && c.pending) setD(c); load(); }, [props.mod]);
  const decide = async (id: string, decision: string) => {
    setBusy(id);
    try {
      const note = decision === "reject" ? ((window as any).prompt("Why reject? (optional)") || "") : "";
      const r = await post("/api/actions/decide", { id, decision, note });
      props.toast(decision === "approve" ? "Approved \u2014 AI executed the action: " + ((r.action && r.action.result) || "").slice(0, 80) : "Rejected \u2014 the AI will not do this", decision === "approve" ? "good" : "warn");
      load();
    } catch (e: any) { props.toast("Could not record decision" + (e && e.message ? ": " + e.message : ""), "bad"); }
    setBusy("");
  };
  return (
    <div className="stagger">
      {d.pending.map((a: any) => (
        <div key={a.id} className="card section-gap act-card">
          <div className="row-between">
            <div className="card-title" style={{ marginBottom: 2 }}>{a.title}</div>
            <span className="pill accent">{fmtNum(a.impact)} {a.impact_label}</span>
          </div>
          <div className="card-sub" style={{ marginTop: 6 }}>{a.detail}</div>
          <div className="row" style={{ gap: 10, marginTop: 14 }}>
            <button className="btn sm primary" disabled={busy === a.id} onClick={() => decide(a.id, "approve")}>
              {busy === a.id ? <span className="spin"><Icon name="loader" size={13} /></span> : <Icon name="check" size={13} />} Approve
            </button>
            <button className="btn sm ghost" disabled={busy === a.id} onClick={() => decide(a.id, "reject")}>
              <Icon name="x" size={13} /> Reject
            </button>
          </div>
        </div>
      ))}
      {!d.pending.length && <div className="card section-gap"><div className="card-sub">No actions waiting — the AI raises one here the moment the data says action is needed.</div></div>}
      {!!d.history.length && <div className="card section-gap"><div className="card-title">Decision log</div><div className="sig-list">
        {d.history.map((h: any) => (
          <div key={(h.id || h.key) + (h.decided_at || "")} className={"sig-row" + (h.status === "approved" ? "" : " risky")}><span className={"sig-kpi " + (h.status === "approved" ? "br-good" : "br-risky")}>{h.status === "approved" ? "APPROVED" : "REJECTED"}</span><span className="sig-tx"><b>{h.title}</b><i>{h.decided_by || "you"} \u00b7 {(h.decided_at || "").slice(0, 16)}{h.result ? " \u00b7 " + h.result : ""}{h.note ? " \u00b7 " + h.note : ""}</i></span></div>
        ))}
      </div></div>}
    </div>
  );
}

function CountUp({ v, suffix }: { v: number; suffix?: string }) {
  const [cur, setCur] = useState(0);
  useEffect(() => {
    const target = Number(v) || 0;
    if (!isFinite(target)) { setCur(0); return; }
    let raf = 0; const t0 = performance.now(); const dur = 900;
    const tick = (t: number) => {
      const p = Math.min(1, (t - t0) / dur);
      setCur(target * (1 - Math.pow(1 - p, 3)));
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [v]);
  return <>{fmtNum(cur)}{suffix || ""}</>;
}

function CommandCenterView(props: ViewProps) {
  const [d, setD] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [busyAlert, setBusyAlert] = useState("");
  const decideAlert = async (a: any, decision: "approve" | "reject") => {
    const id = a.id || "";
    setBusyAlert(id);
    try {
      const r = await post("/api/alerts/decide", { id, decision, note: "" });
      const em = r.email && r.email.detail ? " · " + r.email.detail : "";
      props.toast(decision === "approve" ? ((r.result || "AI executed the action") + em) : "Alert dismissed - it stays hidden", decision === "approve" ? "good" : "warn");
      load(true);
    } catch (e: any) { props.toast(e.message, "error"); }
    setBusyAlert("");
  };
  const load = (fresh = false) => {
    setBusy(true);
    api("/api/command" + (fresh ? "?fresh=1" : "")).then((r: any) => { setD(r); setBusy(false); }).catch(() => setBusy(false));
  };
  useEffect(() => { load(); }, []);
  useEffect(() => { if (props.dataV) load(true); }, [props.dataV]);
  // auto-refresh so freed alert slots refill on screen when the cool-down expires
  useEffect(() => {
    const t = setInterval(() => api("/api/command").then((r: any) => setD(r)).catch(() => {}), 60000);
    return () => clearInterval(t);
  }, []);
  if (!d) return (
    <div className="stagger">
      <div className="skel" style={{ height: 150 }} />
      <div className="cc-mods">
        {[0, 1, 2, 3].map((k) => <div key={k} className="skel" style={{ height: 120 }} />)}
      </div>
      <div className="skel" style={{ height: 230 }} />
      <div className="card-sub" style={{ textAlign: "center", padding: "6px 0" }}>Assembling the company command center...</div>
    </div>
  );
  const H = d.health;
  const hs = (x: number) => (x >= 70 ? "good" : x >= 45 ? "warn" : "bad");
  const mods = [
    { id: "sales", kicker: "SALES", score: H.growth, value: fmtNum(d.sales.revenue), unit: "revenue",
      sub: "trend " + (d.sales.trend > 0 ? "+" : "") + d.sales.trend + "% vs prior month - " + fmtNum(d.sales.orders) + " orders" },
    { id: "finance", kicker: "FINANCIAL", score: H.profitability, value: d.finance.net_margin.toFixed(1) + "%", unit: "net margin",
      sub: "net profit " + fmtNum(d.finance.net_profit) + " - opex " + fmtNum(d.finance.opex) },
    { id: "inventory", kicker: "INVENTORY", score: H.inventory, value: String(d.inventory.urgent_count), unit: "urgent SKUs",
      sub: fmtNum(d.inventory.stock_value) + " stock value - " + fmtNum(d.inventory.at_risk_value) + " at risk" },
    { id: "crm", kicker: "CUSTOMERS", score: H.customers, value: fmtNum(d.crm.customers), unit: "customers",
      sub: d.crm.churn_count + " churn watch - NPS " + d.crm.nps + " - " + fmtNum(d.crm.open_tickets) + " open tickets" },
  ];
  return (
    <div className="stagger">
      <div className="card br-hero">
        <div className="br-hero-glow" />
        <div className="row-between br-hero-row">
          <div className="row" style={{ gap: 16 }}>
            <div className="br-hero-badge"><Icon name="sparkle" size={17} /></div>
            <div>
              <div className="br-hero-kicker">AI BUSINESS COMMAND CENTER</div>
              <div className="br-hero-title">Company health, alerts and the daily briefing - one screen</div>
              <div className="br-hero-sub">Everything below is computed live from the shared gold tables across all four modules.</div>
            </div>
          </div>
        </div>
        <div className="br-hero-strip">
          <div className="br-stat"><span>REVENUE</span><b><CountUp v={d.sales.revenue} /></b></div>
          <div className="br-stat"><span>NET PROFIT</span><b><CountUp v={d.finance.net_profit} /></b></div>
          <div className="br-stat"><span>NET MARGIN</span><b><CountUp v={d.finance.net_margin} suffix="%" /></b></div>
          <div className="br-stat"><span>URGENT SKUS</span><b><CountUp v={d.inventory.urgent_count} /></b></div>
          <div className="br-stat"><span>AT RISK</span><b><CountUp v={d.inventory.at_risk_value} /></b></div>
          <div className="br-stat"><span>CHURN STAKE</span><b><CountUp v={d.crm.churn_stake} /></b></div>
        </div>
      </div>
      <div className="cc-mods">
        {mods.map((m) => (
          <div key={m.id} className="cc-mod">
            <div className="row-between" style={{ marginBottom: 8 }}>
              <span className="br-hero-kicker">{m.kicker}</span>
              <span className={"cc-status " + hs(m.score)}>{hs(m.score) === "good" ? "ON TRACK" : hs(m.score) === "warn" ? "WATCH" : "ACT NOW"}</span>
            </div>
            <div className="cc-value">{m.value} <i>{m.unit}</i></div>
            <div className="cc-sub">{m.sub}</div>
            <div className="cc-bar"><i style={{ width: m.score + "%" }} data-t={hs(m.score)} /></div>
            <div className="cc-score">health {m.score}/100</div>
          </div>
        ))}
      </div>
      <FlowMap nav={props.nav} />
            <div className="card section-gap">
        <div className="row-between">
          <div className="card-title" style={{ marginBottom: 2 }}>Actions required</div>
          <span className="pill bad">{d.alerts.length} active</span>
        </div>
        <div className="card-sub" style={{ marginBottom: 4 }}>Cross-module risks ranked by value at stake</div>
        <div className="cc-alerts">
          {d.alerts.map((a: any, i: number) => (
            <div key={a.id || i} className="cc-alert">
              <div className="row-between" style={{ marginBottom: 6 }}>
                <span className="cc-rank" style={{ color: "var(--bad)" }}>{fmtNum(a.value)}</span>
                <span className="pill bad">{a.module}</span>
              </div>
              <b className="cc-opp-title">{a.text}</b>
              <div className="cc-sub">{a.sub}</div>
              {props.canDecide !== false && (
              <div className="cc-alert-acts">
                <button className="cc-act ok" disabled={busyAlert === (a.id || String(i))}
                        onClick={(e) => { e.stopPropagation(); decideAlert(a, "approve"); }}>
                  {busyAlert === (a.id || String(i)) ? <span className="spin"><Icon name="loader" size={12} /></span> : <Icon name="check" size={12} />} Accept</button>
                <button className="cc-act no" disabled={busyAlert === (a.id || String(i))}
                        onClick={(e) => { e.stopPropagation(); decideAlert(a, "reject"); }}>
                  Dismiss
                </button>
              </div>
              )}
            </div>
          ))}
          {!d.alerts.length && <div className="card-sub" style={{ padding: "8px 0" }}>No critical alerts right now.</div>}
        </div>
      </div>

      <div className="card section-gap">
        <div className="row-between">
          <div className="card-title" style={{ marginBottom: 2 }}>Opportunities</div>
          <span className="pill good">{d.opportunities.length} open</span>
        </div>
        <div className="card-sub" style={{ marginBottom: 4 }}>Ranked by expected business value: profit + revenue + cash, weighted by implementation effort and confidence</div>
        <div className="cc-opps">
            {d.opportunities.map((o: any) => (
              <div key={o.priority} className={"cc-opp" + (o.priority === 1 ? " top" : "")}>
                <div className="row-between" style={{ marginBottom: 8 }}>
                  <span className="cc-rank">#{o.priority}</span>
                  <span className="pill neutral">{o.value_score}/100 value</span>
                </div>
                <b className="cc-opp-title">{o.title}</b>
                <div className="cc-sub">{o.sub}</div>
                <div className="cc-metrics">
                  <span><i>Revenue</i><b>{fmtNum(o.revenue_opportunity)}</b></span>
                  <span><i>Profit</i><b className="br-good">{fmtNum(o.profit_improvement)}</b></span>
                  <span><i>Effort</i><b className={"cc-" + o.effort.toLowerCase()}>{o.effort}</b></span>
                  <span><i>Confidence</i><b className={"cc-conf-" + o.confidence.toLowerCase()}>{o.confidence}</b></span>
                </div>
              </div>
            ))}
            {!d.opportunities.length && <div className="card-sub" style={{ padding: "8px 0" }}>No open opportunities right now.</div>}
          </div>
      </div>
      <div className="card section-gap">
        <div className="row-between">
          <div>
            <div className="br-hero-kicker">AI-GENERATED DAILY EXECUTIVE BRIEFING</div>
            <div className="card-sub" style={{ marginTop: 4 }}>Written by the AI from every dataset - updated {(d.briefing_at || "").slice(0, 16).replace("T", " ")}</div>
          </div>
          <button className="btn sm ghost" disabled={busy} onClick={() => load(true)}>
            {busy ? <span className="spin"><Icon name="loader" size={13} /></span> : <Icon name="sparkle" size={13} />} Regenerate
          </button>
        </div>
        {d.report && (
          <div className="cc-report">
            <div className="cc-rpt"><div className="br-hero-kicker">OVERALL BUSINESS SITUATION</div><p>{d.report.situation}</p></div>
            <div className="cc-rpt"><div className="br-hero-kicker">TOP 3 FINDINGS</div><ol>{d.report.findings.map((f: string, i: number) => <li key={i}>{f}</li>)}</ol></div>
            <div className="cc-rpt risky"><div className="br-hero-kicker">BIGGEST BUSINESS RISK</div><p>{d.report.risk}</p></div>
            <div className="cc-rpt"><div className="br-hero-kicker">RECOMMENDED PRIORITIES</div><ol>{d.report.priorities.map((f: string, i: number) => <li key={i}>{f}</li>)}</ol></div>
            <div className="cc-rpt"><div className="br-hero-kicker">EXECUTIVE OUTLOOK - NEXT 30 DAYS</div><p>{d.report.outlook}</p></div>
          </div>
        )}
      </div>
    </div>
  );
}

function DataTable(props: { cols: { key: string; label: string; align?: string; fmt?: (v: any, row: any) => any; w?: string }[]; rows: any[]; sortKey?: string; desc?: boolean; onRowClick?: (row: any) => void; maxH?: number; empty?: string; rowKey?: string }) {
  const [sk, setSk] = useState(props.sortKey || props.cols[0].key);
  const [desc, setDesc] = useState(props.desc !== false);
  const sorted = (props.rows || []).slice().sort((a: any, b: any) => {
    const va = a[sk], vb = b[sk];
    const n = (typeof va === "number" && typeof vb === "number") ? va - vb : String(va ?? "").localeCompare(String(vb ?? ""));
    return desc ? -n : n;
  });
  const click = (k: string) => { if (k === sk) setDesc(!desc); else { setSk(k); setDesc(true); } };
  return (
    <div className="dt-wrap" style={props.maxH ? { maxHeight: props.maxH, overflowY: "auto" } : undefined}>
      <table className="dt">
        <thead>
          <tr>{props.cols.map((c: any) => (
            <th key={c.key} style={{ textAlign: (c.align || "right") as any, width: c.w }}
              className={"sortable" + (sk === c.key ? " on" : "")} onClick={() => click(c.key)}>
              {c.label}{sk === c.key ? <span className="sort-ind">{desc ? "▾" : "▴"}</span> : null}
            </th>
          ))}</tr>
        </thead>
        <tbody>
          {sorted.map((r: any) => (
            <tr key={r[props.rowKey || "id"] || JSON.stringify(r).slice(0, 24)}
              onClick={props.onRowClick ? () => props.onRowClick(r) : undefined}
              className={props.onRowClick ? "clk" : ""}>
              {props.cols.map((c: any) => (
                <td key={c.key} style={{ textAlign: (c.align || "right") as any }}>
                  {c.fmt ? c.fmt(r[c.key], r) : (r[c.key] ?? "—")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {sorted.length === 0 && <div className="card-sub" style={{ padding: "10px 4px" }}>{props.empty || "No rows"}</div>}
    </div>
  );
}

function Store360Modal(props: { storeId: string; onClose: () => void }) {
  const [d, setD] = useState<any>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    api(`/api/store360/${props.storeId}`).then(setD).catch((e: any) => setErr(e.message));
  }, [props.storeId]);
  return (
    <div className="s360-wrap" onClick={props.onClose}>
      <div className="s360" onClick={(e: any) => e.stopPropagation()}>
        <div className="row-between" style={{ marginBottom: 14 }}>
          <div className="row" style={{ gap: 12 }}>
            <div className="br-hero-badge" style={{ width: 34, height: 34, fontSize: 13 }}>{props.storeId}</div>
            <div>
              <div className="br-hero-kicker">STORE 360 — EVERY MODULE, ONE VIEW</div>
              <div className="br-hero-title" style={{ fontSize: 16 }}>{d ? `${props.storeId} · ${d.city}` : props.storeId}</div>
            </div>
          </div>
          <button className="btn sm ghost" onClick={props.onClose}><Icon name="x" size={13} /> Close</button>
        </div>
        {err && <div className="card-sub">{err}</div>}
        {!d && !err && <div className="row" style={{ gap: 12, padding: 24 }}><span className="spin"><Icon name="loader" size={18} /></span><span className="card-sub">Assembling the cross-module dossier…</span></div>}
        {d && (
          <React.Fragment>
            <div className="br-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: 10 }}>
              <div className="br-ds">
                <div className="br-hero-kicker">SALES</div>
                <div className="br-total" style={{ fontSize: 17 }}>{fmtNum(d.sales.revenue_90d)}</div>
                <div className="card-sub" style={{ margin: 0, fontSize: 11 }}>90-day revenue · {fmtNum(d.sales.revenue_all)} lifetime</div>
              </div>
              <div className="br-ds">
                <div className="br-hero-kicker">INVENTORY</div>
                <div className="br-total" style={{ fontSize: 17 }}>{fmtNum(d.inventory.stock_value)}</div>
                <div className="card-sub" style={{ margin: 0, fontSize: 11 }}>{d.inventory.skus} SKUs · {d.inventory.urgent} urgent · {d.inventory.dead} dead</div>
              </div>
              <div className="br-ds">
                <div className="br-hero-kicker">FINANCIAL</div>
                <div className="br-total" style={{ fontSize: 17 }}>{fmtNum(d.finance.net_profit)}</div>
                <div className="card-sub" style={{ margin: 0, fontSize: 11 }}>net profit · <b className={d.finance.net_margin >= 0 ? "br-good" : "br-risky"}>{d.finance.net_margin.toFixed(1)}%</b> margin</div>
              </div>
              <div className="br-ds">
                <div className="br-hero-kicker">CRM</div>
                <div className="br-total" style={{ fontSize: 17 }}>{fmtNum(d.crm.customers)}</div>
                <div className="card-sub" style={{ margin: 0, fontSize: 11 }}>customers · <b className="br-risky">{d.crm.at_risk} at risk</b></div>
              </div>
            </div>
            <div className="two-col" style={{ marginTop: 12 }}>
              <div>
                <div className="br-hero-kicker" style={{ marginBottom: 6 }}>REVENUE BY CATEGORY · LAST 90 DAYS</div>
                {d.sales.category_mix && d.sales.category_mix.length ? (
                  <DonutChart labels={d.sales.category_mix.map((c: any) => c.category)} values={d.sales.category_mix.map((c: any) => c.revenue)} />
                ) : <div className="card-sub">No category data for this store</div>}
              </div>
              <div>
                <div className="br-hero-kicker" style={{ marginBottom: 6 }}>TOP PRODUCTS · TOP CUSTOMERS</div>
                <div className="ins-list">
                  {d.sales.top_products.slice(0, 3).map((x: any) => (
                    <div className="row-between" key={x.product_name} style={{ padding: "4px 0" }}><span style={{ fontSize: 12 }}>{x.product_name}</span><b style={{ fontSize: 12 }}>{fmtNum(x.revenue)}</b></div>
                  ))}
                  <div className="br-hero-kicker" style={{ margin: "8px 0 4px" }}>BEST CUSTOMERS</div>
                  {d.crm.top_customers.slice(0, 3).map((x: any) => (
                    <div className="row-between" key={x.name} style={{ padding: "4px 0" }}>
                      <div className="row" style={{ gap: 8 }}><span style={{ fontSize: 12 }}>{x.name}</span><span className="pill sm good">{x.segment}</span></div>
                      <b style={{ fontSize: 12 }}>{fmtNum(x.revenue)}</b>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </React.Fragment>
        )}
      </div>
    </div>
  );
}

function InventoryView(props: ViewProps) {
  const [data, setData] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const load = (fresh = false) => {
    setBusy(true); setData(null);
    api(`/api/retail/inventory${fresh ? "?fresh=1" : ""}`).then((r) => { setData(r); setBusy(false); })
      .catch((e: any) => { props.toast(e.message, "error"); setBusy(false); });
  };
  useEffect(() => { load(); }, []);
  useEffect(() => { if (props.dataV) load(true); }, [props.dataV]);
  const urgent: any[] = (data && data.urgent) || [];
  const dead: any[] = (data && data.dead) || [];
  return (
    <div className="stagger">
      <div className="card br-hero">
        <div className="br-hero-glow" />
        <div className="row-between br-hero-row">
          <div className="row" style={{ gap: 16 }}>
            <div className="br-hero-badge"><Icon name="shield" size={17} /></div>
            <div>
              <div className="br-hero-kicker">SAFEGUARD REVENUE</div>
              <div className="br-hero-title">Inventory Intelligence</div>
              <div className="br-hero-sub">Live days-of-stock for every store and SKU — reorder before a sale is lost, release cash from dead stock</div>
            </div>
          </div>
          <div className="row" style={{ gap: 8 }}>
            {data && <span className="pill neutral">{data.stores} stores · {data.skus} SKUs</span>}
            <button className="btn sm ghost" disabled={busy} onClick={() => load(true)}>
              {busy ? <span className="spin"><Icon name="loader" size={13} /></span> : <Icon name="play" size={13} />} Refresh
            </button>
          </div>
        </div>
        {data && (
          <div className="br-hero-strip">
            <div className="br-stat"><span>STOCK VALUE</span><b>{fmtNum(data.stock_value)}</b></div>
            <div className="br-stat"><span>URGENT SKUs</span><b className="br-risky">{data.urgent_count}</b></div>
            <div className="br-stat"><span>REVENUE AT RISK</span><b className="br-risky">{fmtNum(data.at_risk_value)}</b></div>
            <div className="br-stat"><span>DEAD STOCK CASH</span><b>{fmtNum(data.dead_stock_value)}</b></div>      </div>
        )}
      </div>

      {busy && !data && (
        <div className="card section-gap">
          <div className="row" style={{ gap: 14 }}>
            <span className="spin"><Icon name="loader" size={22} /></span>
            <div>
              <div className="card-title" style={{ marginBottom: 2 }}>Scanning every shelf</div>
              <div className="card-sub">Joining 90-day sales velocity with stock levels across all stores</div>
            </div>
          </div>
        </div>
      )}

      {data && (
        <React.Fragment>
          <div className="card section-gap">
            <div className="row" style={{ gap: 12, marginBottom: 14 }}>
              <div className="ml-tile"><Icon name="alert" size={15} /></div>
              <div>
                <div className="br-hero-kicker">REORDER NOW — {data.urgent_count} LINES</div>
                <div className="card-sub" style={{ marginBottom: 0 }}>
                  {data.urgent_count > 0
                    ? <>Cover runs out before replenishment arrives · order {fmtNum(data.reorder_units)} units to protect {fmtNum(data.at_risk_value)} in revenue</>
                    : <>Every shelf is replenished ahead of its lead time — nothing needs reordering today. Run "Simulate next day" in Pipeline to stress-test the shelves.</>}
                </div>
              </div>
            </div>
            <DataTable sortKey="days_left" rows={urgent} rowKey="store" cols={[
              { key: "product", label: "Product", align: "left", fmt: (v: any, r: any) => <React.Fragment><b>{v}</b><div className="br-meta" style={{ marginTop: 2 }}>{r.store} · {r.city} · {r.category}</div></React.Fragment> },
              { key: "days_left", label: "Days left", fmt: (v: any, r: any) => <span className="pill sm bad">{Math.ceil(v)}d · vs {r.lead_time}d lead</span> },
              { key: "reorder_qty", label: "Order now", fmt: (v: any) => <b style={{ color: "var(--accent, #6366f1)" }}>+{v} units</b> },
              { key: "at_risk", label: "Revenue at risk", fmt: (v: any) => <b style={{ color: "#f87171" }}>₹{Math.round(v).toLocaleString("en-IN")}</b> },
              { key: "velocity", label: "Velocity/day", fmt: (v: any) => v.toFixed(1) },
              { key: "supplier", label: "Supplier", align: "left", fmt: (v: any, r: any) => <React.Fragment>{v}<div className="br-meta" style={{ marginTop: 2 }}>lead {r.lead_time}d</div></React.Fragment> },
            ]} />
          </div>

          <div className="card section-gap">
            <div className="row" style={{ gap: 12, marginBottom: 14 }}>
              <div className="ml-tile"><Icon name="download" size={15} /></div>
              <div>
                <div className="br-hero-kicker">DEAD STOCK — CASH ON SHELVES</div>
                <div className="card-sub" style={{ marginBottom: 0 }}>{data.dead_count} lines with months of cover · {fmtNum(data.dead_stock_value)} sitting in stock</div>
              </div>
            </div>
            <DataTable sortKey="value" rows={dead} rowKey="sku" cols={[
              { key: "product", label: "Product", align: "left", fmt: (v: any, r: any) => <React.Fragment><b>{v}</b><div className="br-meta" style={{ marginTop: 2 }}>{r.store} · {r.city}</div></React.Fragment> },
              { key: "stock", label: "Units held" },
              { key: "days_left", label: "Days of cover", fmt: (v: any) => <b>{Math.round(v)}d</b> },
              { key: "value", label: "Cash locked", fmt: (v: any) => <b>₹{Math.round(v).toLocaleString("en-IN")}</b> },
            ]} />
            <div className="card-sub" style={{ marginTop: 8 }}>Return, transfer or discount these lines to release the cash — sorted by value, click columns to re-sort</div>
          </div>
        </React.Fragment>
      )}
    </div>
  );
}

function domainLabel(d: any): string {
  const n = String((d && d.name) || "");
  if (/sales/i.test(n) && /inventory|stock/i.test(n)) return "Sales & Inventory";
  if (/sales/i.test(n)) return "Sales";
  if (/inventory|stock/i.test(n)) return "Inventory";
  return humanize(n);
}

function autoSalesId(datasets: any[]): string {
  const hit = datasets.find((x: any) => /sales/i.test(String(x.name || "")));
  return (hit || datasets[0] || { id: "" }).id;
}

function AnalyticsView(props: ViewProps) {
  const [ds, setDs] = useState("");
  const [busy, setBusy] = useState(false);
  const [spec, setSpec] = useState<any>(null);
  const [insights, setInsights] = useState<any>(null);
  const [msgs, setMsgs] = useState<any[]>([]);
  const [q, setQ] = useState("");
  const [asking, setAsking] = useState(false);

  useEffect(() => { if (!ds && props.datasets.length) setDs(props.initialDs || autoSalesId(props.datasets)); }, [props.datasets]);
  useEffect(() => { if (props.initialDs) setDs(props.initialDs); }, [props.initialDs]);
  useEffect(() => { setSpec(null); setInsights(null); }, [ds]);
  useEffect(() => { if (ds) analyze(); }, [ds]);
  useEffect(() => { if (ds && props.dataV) analyze(); }, [props.dataV]);

  const analyze = async () => {
    if (!ds || busy) return;
    setBusy(true); setSpec(null); setInsights(null);
    try {
      const r = await post("/api/analysis", { dataset_id: ds, prompt: "business analysis", fresh: false });
      setSpec(r.spec); setInsights(r.insights || null);
    } catch (e: any) { props.toast(e.message, "error"); }
    setBusy(false);
  };

  const ask = async () => {
    if (!q.trim() || asking) return;
    const question = q.trim(); setQ("");
    const next = [...msgs, { role: "user", content: question }];
    setMsgs(next); setAsking(true);
    try {
      const r = await post("/api/ai/chat", { dataset_id: ds, messages: next.slice(-8) });
      setMsgs([...next, { role: "assistant", content: r.answer }]);
    } catch (e: any) { props.toast(e.message, "error"); }
    setAsking(false);
  };

  const ins = insights;
  const autoName = ((props.datasets.find((x: any) => x.id === ds) || {}).name) || "";
  return (
    <div className="stagger">
      <div className="card">
        <div className="row" style={{ gap: 12, marginBottom: 16 }}>
          <div className="ml-tile lg"><Icon name="chart" size={20} /></div>
          <div>
            <div className="card-title" style={{ marginBottom: 2 }}>Analytics</div>
            <div className="card-sub">Reads the pipeline's gold layer — the same curated tables every intelligence module runs on. The AI writes the complete analysis, charts render on their own, and you can ask the data anything</div>
          </div>
          <div className="row" style={{ gap: 8, marginLeft: "auto" }}>
            {autoName && <span className="pill neutral">{autoName}</span>}
            <button className="btn sm ghost" disabled={!ds || busy} onClick={analyze}>
              {busy ? <span className="spin"><Icon name="loader" size={13} /></span> : <Icon name="play" size={13} />} Re-run
            </button>
          </div>
        </div>

        <ModuleLinks nav={props.nav} />
      </div>

      {busy && (
        <div className="card theme-card ins-card section-gap">
          <div className="row" style={{ gap: 14 }}>
            <span className="spin"><Icon name="loader" size={22} /></span>
            <div>
              <div className="card-title" style={{ marginBottom: 2 }}>Your analysis is being written</div>
              <div className="card-sub">The AI reads every column, computes the numbers and writes the executive report — just a moment</div>
            </div>
          </div>
        </div>
      )}

      {spec && ins && (
        <div className="card theme-card ins-card section-gap">
          <div className="row-between">
            <div className="row" style={{ gap: 12 }}>
              <div className="ml-tile lg"><Icon name="filetext" size={20} /></div>
              <div>
                <div className="card-title" style={{ marginBottom: 2 }}>{spec.title}</div>
                <div className="card-sub">{spec.summary}</div>
              </div>
            </div>
            <span className="pill grad">Analysis report</span>
          </div>
          {(ins.headline || []).length > 0 && (
            <div className="ins-head">
              {ins.headline.map((h: any) => (
                <div className="ins-chip" key={h.label}><span>{h.label}</span><b title={h.value}>{h.value}</b></div>
              ))}
            </div>
          )}
          {ins.executive && <div className="ins-exec">{ins.executive}</div>}
          {(ins.findings || []).length > 0 && (
            <div className="ins-list">
              {ins.findings.map((f: any, fi: number) => (
                <div className="ins-item enter" style={{ animationDelay: `${fi * 70}ms` }} key={fi}>
                  <div className="ins-ico"><Icon name={f.icon} size={15} /></div>
                  <div>
                    <div className="ins-title">{f.title}</div>
                    <div className="ins-detail">{f.detail}</div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <VizView {...props} initialDs={ds} />

      <div className="card section-gap">
        <div className="row" style={{ gap: 12 }}>
          <div className="ml-tile"><Icon name="sparkle" size={15} /></div>
          <div>
            <div className="card-title">Ask this data anything</div>
            <div className="card-sub">Conversational analysis grounded in the selected dataset — ask follow-ups any time</div>
          </div>
        </div>
        {msgs.length > 0 && (
          <div style={{ marginTop: 14, display: "grid", gap: 10 }}>
            {msgs.map((mm: any, i: number) => (
              <div className="row" key={i} style={{ justifyContent: mm.role === "user" ? "flex-end" : "flex-start" }}>
                <div style={{ maxWidth: "78%", padding: "10px 14px", borderRadius: 12, background: mm.role === "user" ? "var(--tint-3)" : "var(--surface-2)", border: "1px solid var(--border)", fontSize: 13, lineHeight: 1.55, color: "var(--text)", whiteSpace: "pre-wrap" }}>
                  {mm.content}
                </div>
              </div>
            ))}
          </div>
        )}
        {asking && (
          <div className="row" style={{ marginTop: 12, gap: 8 }}>
            <span className="spin"><Icon name="loader" size={13} /></span>
            <span style={{ fontSize: 12, color: "var(--text-dim)" }}>Thinking…</span>
          </div>
        )}
        <div className="row" style={{ marginTop: 12, gap: 10 }}>
          <input className="fld" style={{ flex: 1, margin: 0 }} placeholder="e.g. why is the weakest segment underperforming?" value={q}
            onChange={(e: any) => setQ(e.target.value)} onKeyDown={(e: any) => { if (e.key === "Enter") ask(); }} />
          <button className="btn primary" disabled={!q.trim() || asking} onClick={ask}><Icon name="send" size={13} /> Ask</button>
        </div>
      </div>
    </div>
  );
}

function AIView(props: ViewProps) {
  const [ds, setDs] = useState("");
  useEffect(() => { if (!ds && props.datasets.length) setDs(props.datasets[0].id); }, [props.datasets]);
  const [ins, setIns] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [msgs, setMsgs] = useState<any[]>([]);
  const [q, setQ] = useState("");
  const [asking, setAsking] = useState(false);
  const [ctxOpen, setCtxOpen] = useState(true);

  const autoTried = useRef("");
  const generate = async (auto = false) => {
    if (!ds) return;
    setBusy(true); setIns(null);
    try { setIns(await post("/api/ai/insights", { dataset_id: ds })); }
    catch (e: any) { if (!auto) props.toast(e.message, "error"); }
    setBusy(false);
  };
  useEffect(() => {
    if (ds && autoTried.current !== ds) { autoTried.current = ds; generate(true); }
  }, [ds]);

  const send = async (override?: string) => {
    const question = (override ?? q).trim();
    if (!ds || !question) return;
    setQ("");
    const history = [...msgs, { role: "user", text: question }];
    setMsgs(history);
    setAsking(true);
    try {
      const r = await post("/api/ai/chat", { dataset_id: ds, messages: history.map((m) => ({ role: m.role, content: m.text })) });
      setMsgs([...history, { role: "assistant", text: r.answer || "(no answer)", chart: r.chart }]);
    } catch (e: any) { props.toast(e.message, "error"); setMsgs(history.slice(0, -1)); }
    setAsking(false);
  };

  if (props.datasets.length === 0) return <EmptyDatasets />;
  return (
    <div className="stagger">
      <div className="card chat-panel">
        <div className="row-between chat-head">
          <div className="row" style={{ gap: 12 }}>
            <div className="ai-avatar lg"><Icon name="sparkle" size={18} /></div>
            <div>
              <div className="chat-title">AI analyst</div>
              <div className="chat-subtitle">{ds ? "Grounded in your live data — answers with numbers and charts" : "Choose a dataset to start"}</div>
            </div>
          </div>
          <div className="row" style={{ gap: 10, alignItems: "center" }}>
            <DatasetPicker datasets={props.datasets} value={ds} onChange={setDs} />
            <button className="btn sm ghost" disabled={!ds || busy} onClick={() => generate()} title="Re-run auto-analysis">
              {busy ? <span className="spin"><Icon name="loader" size={13} /></span> : <Icon name="sparkle" size={13} />}
            </button>
          </div>
        </div>
        {busy && (
          <div className="ctx-strip">
            <span className="spin"><Icon name="loader" size={13} /></span>
            <span style={{ fontSize: 12.5, color: "var(--text-dim)" }}>Analyzing the dataset — profiling columns, quality and patterns…</span>
          </div>
        )}
        {ins && !busy && (
          <div className="ctx-strip">
            <div className="row-between" style={{ cursor: "pointer" }} onClick={() => setCtxOpen(!ctxOpen)}>
              <span className="ctx-label"><Icon name="bulb" size={13} /> Auto-analysis of this dataset</span>
              <span className="ctx-toggle">{ctxOpen ? "Hide" : "Show " + ((ins.insights || []).length + (ins.anomalies || []).length) + " findings"}</span>
            </div>
            {ctxOpen && (
              <div className="ctx-body">
                <div className="ctx-summary">{ins.summary}</div>
                {(ins.insights || []).slice(0, 3).map((t: string, k: number) => (
                  <div key={k} className="ctx-insight"><Icon name="check" size={12} />{t}</div>
                ))}
                {(ins.anomalies || []).length > 0 && (
                  <div className="ctx-anom"><Icon name="alert" size={12} />{(ins.anomalies || []).length} anomaly signal{(ins.anomalies || []).length > 1 ? "s" : ""} detected</div>
                )}
              </div>
            )}
          </div>
        )}
        {msgs.length === 0 ? (
          <div className="chat-empty">
            <div className="ai-avatar lg"><Icon name="sparkle" size={20} /></div>
            <div className="chat-empty-t">Ask anything about your data</div>
            <div className="chat-empty-s">Follow-ups keep the full conversation context</div>
            <div className="chat-suggest">
              {["Which group performs best?", "Summarize the main patterns", "Show me a chart of the top groups", "Any data quality risks?"].map((s) => (
                <button key={s} className="chip" onClick={() => send(s)} disabled={!ds}>{s}</button>
              ))}
            </div>
          </div>
        ) : (
          <div className="chat-scroll">
            {msgs.map((m, k) =>
              m.role === "user" ? (
                <div key={k} className="chat-msg mine"><div className="bubble-user">{m.text}</div></div>
              ) : (
                <div key={k} className="chat-msg">
                  <div className="ai-avatar"><Icon name="sparkle" size={13} /></div>
                  <div className="bubble-ai">
                    {m.chart && m.chart.labels && (
                      <div className="chat-chart">
                        <div className="dash-tile-title">{m.chart.title || "Chart"}</div>
                        {m.chart.labels.length > 5
                          ? <BarChart data={m.chart.labels.map((l: string, b: number) => ({ label: String(l), value: m.chart.values[b] }))} height={200} />
                          : <DonutChart labels={m.chart.labels.map((l: string) => String(l))} values={m.chart.values} />}
                      </div>
                    )}
                    <div>{m.text}</div>
                  </div>
                </div>
              )
            )}
            {asking && (
              <div className="chat-msg">
                <div className="ai-avatar"><Icon name="sparkle" size={13} /></div>
                <div className="bubble-ai"><span className="tdots"><span /><span /><span /></span></div>
              </div>
            )}
          </div>
        )}
        <div className="chat-input">
          <input className="fld chat-fld" placeholder={ds ? "Ask a question… (Enter to send)" : "Choose a dataset above first"} value={q} onChange={(e: any) => setQ(e.target.value)} onKeyDown={(e: any) => e.key === "Enter" && send()} disabled={!ds || asking} />
          <button className="btn primary chat-send" disabled={!ds || !q.trim() || asking} onClick={() => send()}>
            {asking ? <span className="spin"><Icon name="loader" size={14} /></span> : <Icon name="sparkle" size={14} />} {asking ? "Thinking…" : "Send"}
          </button>
        </div>
      </div>
    </div>
  );
}
// ---------------------------------------------------------------- visualize

function VizView(props: ViewProps) {
  const [ds, setDs] = useState("");
  useEffect(() => { if (props.initialDs && props.initialDs !== ds) setDs(props.initialDs); }, [props.initialDs]);
  const [data, setData] = useState<any>(null);
  const [insights, setInsights] = useState<any>(null);
  const [drill, setDrill] = useState<{ label: string; value: number } | null>(null);
  const [decisions, setDecisions] = useState<any[]>([]);
  const [note, setNote] = useState("");
  const [why, setWhy] = useState<any>(null);
  const [whyBusy, setWhyBusy] = useState(false);
  const [metric, setMetric] = useState("");
  const [dim, setDim] = useState("");
  const [loading, setLoading] = useState(false);
  useEffect(() => { if (!ds && props.datasets.length) setDs(props.datasets[0].id); }, [props.datasets]);

  const cols: Col[] = (data && data.columns) || [];
  const rows: Row[] = (data && data.rows) || [];

  useEffect(() => {
    if (!ds) { setData(null); setInsights(null); return; }
    setLoading(true);
    api(`/api/data/${ds}`).then((r) => { setData(r); setMetric(""); setDim(""); setLoading(false); }).catch((e: any) => { props.toast(e.message, "error"); setLoading(false); });
    setInsights(null);
    api(`/api/data/${ds}/insights`).then(setInsights).catch(() => setInsights(null));
    api(`/api/decisions?dataset_id=${ds}`).then((r) => setDecisions(r.decisions || [])).catch(() => {});
  }, [ds]);
  const addNote = () => {
    if (!note.trim() || !ds) return;
    const dname = (props.datasets || []).find((x: any) => x.id === ds)?.name || ds;
    api("/api/decisions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ dataset_id: ds, dataset: dname, anchor: dim ? `${dim} view` : "chart", text: note }) })
      .then((r) => { setDecisions(r.decisions || []); setNote(""); props.toast("Saved to decision log", "success"); })
      .catch((e: any) => props.toast(e.message, "error"));
  };
  const delNote = (id: string) => api(`/api/decisions/${id}`, { method: "DELETE" }).then((r) => setDecisions(r.decisions || [])).catch(() => {});

  useEffect(() => {
    if (data && !metric) {
      const nums: Col[] = (data.columns || []).filter(isNum);
      if (nums.length) setMetric(nums[0].name);
    }
  }, [data, metric]);

  const cats: Col[] = cols.filter((c) => !isNum(c) && c.name !== metric);
  useEffect(() => {
    if (cols.length && !dim && rows.length) {
      const p = pickDimensions(cols, rows);
      const def = (p.group && cats.find((x) => x.name === p.group.name)) || cats[0];
      if (def) setDim(def.name);
    }
  }, [cols.length, rows.length]);



  if (props.datasets.length === 0) return <EmptyDatasets />;

  const auto = pickDimensions(cols, rows);
  const timeName = auto.timeCol ? auto.timeCol.name : null;

  let ranked: { label: string; value: number }[] = [];
  let total = 0, avg = 0, groups = 0;
  let top: { label: string; value: number } | null = null;
  if (rows.length && metric && dim) {
    const agg: Record<string, number> = {};
    const seen: Record<string, boolean> = {};
    rows.forEach((r) => { const k = String(r[dim]); agg[k] = (agg[k] || 0) + (Number(r[metric]) || 0); seen[k] = true; });
    ranked = Object.entries(agg).map(([l, v]) => ({ label: l, value: v })).sort((a, b) => b.value - a.value).slice(0, 12);
    groups = Object.keys(seen).length;
    total = Object.values(agg).reduce((a, b) => a + b, 0);
    avg = groups ? total / groups : 0;
    top = ranked[0] || null;
  }

  let line: { x: string[]; values: number[] } | null = null;
  if (rows.length && metric && timeName) {
    const series: Record<string, number> = {}; const order: string[] = [];
    rows.forEach((r) => { const k = monthKey(r[timeName]); if (!(k in series)) { series[k] = 0; order.push(k); } series[k] += Number(r[metric]) || 0; });
    const sorted = order.sort();
    line = { x: sorted, values: sorted.map((k) => series[k]) };
  }

  const nGroups = ranked.length;
  const showTrend = !!line;
  const showShare = groups >= 2;
  const usePie = groups >= 2 && groups <= 4;

  return (
    <div className="stagger">
      <div className="card">
        <div className="row-between" style={{ marginBottom: 16 }}>
          <div className="row" style={{ gap: 12 }}>
            <div className="ml-tile lg viz-tile"><Icon name="barchart" size={20} /></div>
            <div>
              <div className="card-title" style={{ marginBottom: 2 }}>{props.initialDs ? "Automatic charts" : "Explore your data visually"}</div>
              <div className="card-sub">Charts are chosen automatically — click any leaderboard row for its records</div>
            </div>
          </div>
          <div className="row" style={{ gap: 8 }}>
          <button className="btn sm ghost" disabled={!rows.length} onClick={() => {
            if (!rows.length) return;
            const head = cols.map((c) => c.name).join(",");
            const lines = rows.map((r) => cols.map((c) => {
              const v = String(r[c.name] ?? "");
              return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
            }).join(","));
            const blob = new Blob([[head].concat(lines).join("\n")], { type: "text/csv" });
            const a = document.createElement("a");
            a.href = URL.createObjectURL(blob);
            a.download = `${ds || "data"}_export.csv`;
            a.click();
            URL.revokeObjectURL(a.href);
            props.toast("CSV exported", "success");
          }}>
            <Icon name="download" size={13} /> Export CSV
          </button>
          <button className="btn sm ghost" disabled={!rows.length || whyBusy} onClick={() => {
            if (!ds || whyBusy) return;
            setWhyBusy(true);
            api("/api/why", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ dataset_id: ds, metric: metric || "" }) })
              .then((r: any) => { setWhy(r); setWhyBusy(false); })
              .catch((e: any) => { props.toast(e.message, "error"); setWhyBusy(false); });
          }}><Icon name="bulb" size={13} /> {whyBusy ? "Analyzing…" : "Why?"}</button>
          </div>
        </div>
        <div className="row" style={{ gap: 14, flexWrap: "wrap", alignItems: "stretch" }}>
          {!props.initialDs && <div className="viz-ctrl enter" style={{ flex: 1, minWidth: 220, maxWidth: 320 }}><DatasetPicker datasets={props.datasets} value={ds} onChange={setDs} /></div>}
          <div className="viz-ctrl enter" style={{ animationDelay: "80ms", minWidth: 180, maxWidth: 260 }}>
            <label className="fld">Metric</label>
            <select className="fld" value={metric} onChange={(e: any) => setMetric(e.target.value)}>
              {cols.filter(isNum).map((c) => <option key={c.name} value={c.name}>{humanize(c.name)}</option>)}
              {!cols.some(isNum) && <option value="">No numeric columns</option>}
            </select>
          </div>
          <div className="viz-ctrl enter" style={{ animationDelay: "160ms", minWidth: 180, maxWidth: 260 }}>
            <label className="fld">Group by</label>
            <select className="fld" value={dim} onChange={(e: any) => setDim(e.target.value)}>
              {cats.map((c) => <option key={c.name} value={c.name}>{humanize(c.name)}</option>)}
              {!cats.length && <option value="">No category columns</option>}
            </select>
          </div>
        </div>
      </div>

      {loading && (
        <React.Fragment>
          <div className="kpi-grid section-gap">
            {[0, 1, 2, 3].map((i) => <div key={i} className="card"><div className="skeleton" style={{ height: 14, width: "40%" }} /><div className="skeleton" style={{ height: 30, width: "65%", marginTop: 12 }} /></div>)}
          </div>
          <div className="card section-gap"><div className="skeleton" style={{ height: 260 }} /></div>
        </React.Fragment>
      )}

      {rows.length > 0 && metric && !loading && (
        <React.Fragment>
          <div className="kpi-grid section-gap">
            <div className="card"><span className="kpi-ic"><Icon name="chart" size={15} /></span><div className="kpi-label">Total {humanize(metric)}</div><div className="kpi-value"><AnimatedNumber value={total} /></div><div className="kpi-trend">sum across all records</div></div>
            <div className="card"><span className="kpi-ic"><Icon name="trend" size={15} /></span><div className="kpi-label">Average per group</div><div className="kpi-value"><AnimatedNumber value={avg} /></div><div className="kpi-trend">across {groups} {humanize(dim)} groups</div></div>
            <div className="card"><span className="kpi-ic"><Icon name="barchart" size={15} /></span><div className="kpi-label">Top {humanize(dim)}</div><div className="kpi-value" style={{ fontSize: 19 }}>{top ? String(top.label).slice(0, 16) : "—"}</div><div className="kpi-trend">{top ? `${fmtNum(top.value)} · ${(total ? (top.value / total) * 100 : 0).toFixed(1)}% of total` : ""}</div></div>
            <div className="card"><span className="kpi-ic"><Icon name="layers" size={15} /></span><div className="kpi-label">Distinct groups</div><div className="kpi-value"><AnimatedNumber value={groups} /></div><div className="kpi-trend">by {humanize(dim)}</div></div>
          </div>

          {showTrend && (
            <div className="card section-gap">
              <div className="row-between" style={{ alignItems: "flex-start", marginBottom: 10 }}>
                <div>
                  <div className="card-title">{humanize(metric)} over time</div>
                  <div className="card-sub">Trend detected in {humanize(timeName)} · monthly totals · {data.layer} layer</div>
                </div>
                <div className="row" style={{ gap: 8 }}>
                  {(() => {
                    const vals = line.values;
                    const peak = Math.max(...vals);
                    const peakI = vals.indexOf(peak);
                    const mean = vals.reduce((a: number, b: number) => a + b, 0) / (vals.length || 1);
                    const growth = vals[0] ? ((vals[vals.length - 1] - vals[0]) / Math.abs(vals[0])) * 100 : 0;
                    return (
                      <React.Fragment>
                        <span className="stat-chip">Peak <b>{fmtNum(peak)}</b><span className="stat-sub">{String(line.x[peakI] ?? "").slice(0, 7)}</span></span>
                        <span className="stat-chip">Average <b>{fmtNum(mean)}</b><span className="stat-sub">{vals.length} periods</span></span>
                        <span className={"stat-chip " + (growth >= 0 ? "pos" : "neg")}><b>{growth >= 0 ? "+" : ""}{growth.toFixed(0)}%</b><span className="stat-sub">first → latest</span></span>
                      </React.Fragment>
                    );
                  })()}
                </div>
              </div>
              <LineChart x={line.x} series={[{ name: humanize(metric), values: line.values }]} />
            </div>
          )}
          <div className="two-col section-gap">
            {nGroups > 8 ? (
              <div className="card viz-main">
                <div className="card-title">{humanize(metric)} by {humanize(dim)} — top {ranked.length}</div>
                <div className="card-sub">{data.layer} layer · {rows.length} rows · hover any bar for exact values</div>
                <RankedBars data={ranked} />
              </div>
            ) : (
              <div className="card viz-main">
                <div className="card-title">{humanize(metric)} by {humanize(dim)} — columns</div>
                <div className="card-sub">{data.layer} layer · {rows.length} rows · top {ranked.length} {humanize(dim)}</div>
                <BarChart data={ranked.map((r) => ({ label: String(r.label).slice(0, 12), value: r.value }))} height={280} />
              </div>
            )}
            <div className="card">
              <div className="card-title">Leaderboard</div>
              <div className="card-sub">Top {Math.min(ranked.length, 8)} {humanize(dim)} — value, share and vs-average</div>
              <div className="lb-list">
                {ranked.slice(0, 8).map((r, i) => {
                  const share = total ? (r.value / total) * 100 : 0;
                  const vs = avg ? r.value / avg : 0;
                  return (
                    <div key={r.label} className="lb-row" title="Click to see the records behind this group" style={{ animationDelay: `${i * 60}ms` }} onClick={() => setDrill({ label: r.label, value: r.value })}>
                      <span className={"lb-rank " + (i === 0 ? "r1" : i === 1 ? "r2" : i === 2 ? "r3" : "")}>{i + 1}</span>
                      <span className="lb-name">{String(r.label).slice(0, 18)}</span>
                      <span className="lb-mid">
                        <span className="lb-bar"><span style={{ width: share + "%" }} /></span>
                        <span className="lb-share">{share.toFixed(1)}%</span>
                      </span>
                      <span className="lb-val num">{fmtNum(r.value)}</span>
                      <span className={"lb-vs " + (vs >= 1 ? "up" : "down")}>{vs >= 1 ? "▲" : "▼"} {vs.toFixed(1)}×</span>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
          {showShare && (
            <div className="two-col section-gap">
              <div className="card viz-main" style={{ display: "flex", alignItems: "center", justifyContent: "center" }}>
                <div>
                  <div className="card-title">{humanize(metric)} share by {humanize(dim)}</div>
                  <div className="card-sub">{usePie ? "Pie" : "Donut"} view · top {Math.min(6, nGroups)} groups by share of total</div>
                  <DonutChart pie={usePie} labels={ranked.slice(0, 6).map((r) => r.label)} values={ranked.slice(0, 6).map((r) => r.value)} />
                </div>
              </div>
              <div className="card">
                <div className="card-title">Share breakdown</div>
                <div className="card-sub">Exact value and share per group</div>
                <div className="lb-list">
                  {ranked.slice(0, 6).map((r, i) => {
                    const share = total ? (r.value / total) * 100 : 0;
                    return (
                      <div key={r.label} className="lb-row">
                        <span className={"legend-dot d" + (i % 6)} />
                        <span className="lb-name">{String(r.label).slice(0, 18)}</span>
                        <span className="lb-val num" style={{ marginLeft: "auto", width: "auto" }}>{fmtNum(r.value)}</span>
                        <span className="lb-vs up">{share.toFixed(1)}%</span>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          )}
          {rows.length > 0 && (
            <div className="card section-gap">
              <div className="card-title">{String(data.layer || "gold").toUpperCase()} layer — records</div>
              <div className="card-sub">{rows.length} rows · showing first 100 · sticky headers</div>
              <div style={{ overflowX: "auto", maxHeight: 460, overflowY: "auto" }}>
                <table className="tbl">
                  <thead><tr>{cols.map((c) => <th key={c.name}>{humanize(c.name)}</th>)}</tr></thead>
                  <tbody>
                    {rows.slice(0, 100).map((r, i) => (
                      <tr key={i} className="enter" style={{ animationDelay: `${Math.min(i, 20) * 25}ms` }}>
                        {cols.map((c) => <td key={c.name} className={isNum(c) ? "num" : ""}>{isNum(c) ? fmtNum(Number(r[c.name])) : String(r[c.name] ?? "—").slice(0, 24)}</td>)}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </React.Fragment>
      )}
      {why && ReactDOM.createPortal(
        <div className="modal-backdrop" onClick={() => setWhy(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="row-between">
              <div>
                <div className="card-title">Why — what drives {why.metric}</div>
                <div className="card-sub">{why.dataset} · {why.layer} layer · {fmtNum(why.rows)} rows analyzed</div>
              </div>
              <button className="btn sm ghost" onClick={() => setWhy(null)}>Close</button>
            </div>
            <div className="card-sub" style={{ margin: "14px 0 6px" }}>Dimensions ranked by how much of {why.metric}'s variation they explain</div>
            {(why.drivers || []).map((dr: any, i: number) => (
              <div key={dr.dim} className="why-dim" style={{ animationDelay: `${i * 60}ms` }}>
                <div className="row-between" style={{ marginBottom: 4 }}><span className="feed-text">{dr.dim}</span><b>{Math.round(dr.eta2 * 100)}%</b></div>
                <div className="why-bar"><div className="why-fill" style={{ width: `${Math.min(100, dr.eta2 * 100)}%` }} /></div>
              </div>
            ))}
            {why.focus && (
              <div style={{ marginTop: 16, padding: "14px 16px", borderRadius: "var(--radius)", background: "var(--tint)", border: "1px solid var(--border)" }}>
                <div className="card-title">Focus: {why.focus.dim}</div>
                <div className="card-sub">Top group “{why.focus.top_group}” is {why.focus.top_share}% of {why.metric}; top 3 groups = {why.focus.concentration}%.</div>
                <div style={{ marginTop: 8 }}>
                  {(why.focus.groups || []).map((gr: any) => (
                    <div key={gr.label} className="row-between" style={{ padding: "7px 0", borderBottom: "1px solid var(--tint)" }}>
                      <span className="feed-text">{gr.label}</span>
                      <span className="row" style={{ gap: 10, alignItems: "center" }}>
                        <span className="feed-meta">{fmtNum(gr.total)} · {gr.share}%</span>
                        <span className="why-bar" style={{ width: 90, display: "inline-block" }}><span className="why-fill" style={{ width: `${gr.share}%`, display: "block" }} /></span>
                      </span>
                    </div>
                  ))}
                </div>
                {why.focus.opportunity > 0 && (
                  <div className="insight-row" style={{ marginTop: 12 }}><Icon name="bulb" size={13} />Lifting “{why.focus.weakest}” to the median group would add ≈{fmtNum(why.focus.opportunity)} to {why.metric}.</div>
                )}
              </div>
            )}
          </div>
        </div>,
        document.body
      )}
      {drill && (
        <div className="modal-backdrop" onClick={() => setDrill(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="row-between">
              <div>
                <div className="card-title">{String(drill.label)} — records</div>
                <div className="card-sub">{rows.filter((r) => dim && String(r[dim]) === String(drill.label)).length} rows · {humanize(dim)}: {String(drill.label).slice(0, 28)} · {humanize(metric)} total {fmtNum(drill.value)}</div>
              </div>
              <button className="btn sm ghost" onClick={() => setDrill(null)}>Close</button>
            </div>
            <div style={{ overflowX: "auto", maxHeight: 380, marginTop: 12 }}>
              <table className="tbl">
                <thead><tr>{cols.map((c) => <th key={c.name}>{humanize(c.name)}</th>)}</tr></thead>
                <tbody>
                  {rows.filter((r) => dim && String(r[dim]) === String(drill.label)).slice(0, 50).map((r, i) => (
                    <tr key={i}>{cols.map((c) => <td key={c.name} className={isNum(c) ? "num" : ""}>{isNum(c) ? fmtNum(Number(r[c.name])) : String(r[c.name] ?? "—").slice(0, 24)}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
      {!rows.length && !loading && <div className="empty section-gap card"><div className="em-icon"><Icon name="barchart" size={38} /></div>Choose a dataset and a metric to explore</div>}
    </div>
  );
}

// ---------------------------------------------------------------- scenario

function ScenarioView(props: ViewProps) {
  const [ds, setDs] = useState("");
  useEffect(() => { if (!ds && props.datasets.length) setDs(props.datasets[0].id); }, [props.datasets]);
  const [data, setData] = useState<any>(null);
  const [deltas, setDeltas] = useState<Record<string, number>>({});
  const [scenName, setScenName] = useState("");
  const [savedScen, setSavedScen] = useState<any[]>([]);

  useEffect(() => {
    if (!ds) { setData(null); return; }
    setDeltas({});
    api(`/api/data/${ds}?layer=gold`).then(setData).catch((e: any) => props.toast(e.message, "error"));
    api("/api/scenarios").then((r) => setSavedScen((r.scenarios || []).filter((s: any) => s.dataset_id === ds))).catch(() => {});
  }, [ds]);

  if (props.datasets.length === 0) return <EmptyDatasets />;
  const meta = props.datasets.find((d) => d.id === ds);
  const needsPipeline = meta && meta.layers.length === 1;

  const rows: Row[] = (data && data.rows) || [];
  const cols: Col[] = (data && data.columns) || [];
  const dim = rows.length ? pickDimensions(cols, rows) : null;
  const gName = dim && dim.group ? dim.group.name : null;
  const metricName = dim && dim.yCol ? dim.yCol.name : null;

  let base: { label: string; value: number }[] = [];
  if (rows.length && gName) {
    const m = metricName && /sum_/.test(metricName) ? metricName : (metricName || "record_count");
    const has = cols.find((c: Col) => c.name === m);
    const use = has ? m : (cols.find((c: Col) => /sum_/.test(c.name)) || { name: "record_count" } as Col).name;
    base = rows
      .map((r) => ({ label: String(r[gName]), value: Number(r[use]) || 0 }))
      .sort((a, b) => b.value - a.value)
      .slice(0, 5);
  }
  const baseTotal = base.reduce((a, b) => a + b.value, 0);
  const scenario = base.map((b) => ({ ...b, value: b.value * (1 + (deltas[b.label] ?? 0) / 100) }));
  const scTotal = scenario.reduce((a, b) => a + b.value, 0);
  const delta = scTotal - baseTotal;
  const deltaPct = baseTotal ? (delta / baseTotal) * 100 : 0;
  const maxV = Math.max(...base.map((b) => Math.abs(b.value)), ...scenario.map((b) => Math.abs(b.value)), 1);

  return (
    <div className="stagger">
      <div className="card">
        <DatasetPicker datasets={props.datasets} value={ds} onChange={setDs} label="Dataset (gold layer)" />
        {needsPipeline && <div style={{ marginTop: 12, fontSize: 12, color: "var(--warn)" }}><span style={{ display: "inline-flex", verticalAlign: "-2px" }}><Icon name="alert" size={13} /></span> This dataset has no gold layer yet — run the pipeline in Data Engineering first.</div>}
      </div>
      {base.length > 0 && (
        <React.Fragment>
          <div className="kpi-grid section-gap">
            <div className="card"><div className="kpi-label">Baseline total</div><div className="kpi-value"><AnimatedNumber value={baseTotal} /></div><div className="kpi-trend">current {humanize(String(metricName || "values"))}</div></div>
            <div className="card"><div className="kpi-label">Scenario total</div><div className="kpi-value"><AnimatedNumber value={scTotal} /></div><div className="kpi-trend">with your adjustments</div></div>
            <div className="card"><div className="kpi-label">Difference</div><div className="kpi-value" style={{ color: delta >= 0 ? "var(--good)" : "var(--bad)" }}>{delta >= 0 ? "+" : ""}{fmtNum(delta)}</div><div className="kpi-trend">{deltaPct >= 0 ? "+" : ""}{deltaPct.toFixed(1)}% vs baseline</div></div>
            <div className="card"><div className="kpi-label">Groups adjusted</div><div className="kpi-value"><AnimatedNumber value={base.filter((b) => (deltas[b.label] ?? 0) !== 0).length} /></div><div className="kpi-trend">of {base.length} top groups</div></div>
          </div>
          <div className="two-col section-gap">
            <div className="card">
              <div className="card-title">What-if controls</div>
              <div className="card-sub">Drag to simulate growth or decline per group</div>
              {base.map((b, i) => (
                <div key={b.label} className="gs-row" style={{ padding: "10px 0" }}>
                  <div className="row-between" style={{ marginBottom: 6 }}>
                    <span style={{ fontSize: 13, fontWeight: 600 }}>{b.label}</span>
                    <span className="num" style={{ color: (deltas[b.label] ?? 0) >= 0 ? "var(--good)" : "var(--bad)" }}>{deltas[b.label] ? `${(deltas[b.label] ?? 0) > 0 ? "+" : ""}${deltas[b.label]}%` : "—"}</span>
                  </div>
                  <input className="slider" type="range" min={-50} max={100} step={5} value={deltas[b.label] ?? 0} onChange={(e: any) => setDeltas({ ...deltas, [b.label]: Number(e.target.value) })} style={{ animation: `itemIn 0.4s ${i * 0.06}s backwards` }} />
                  <div style={{ fontSize: 11, color: "var(--text-faint)", marginTop: 4 }}>{fmtNum(b.value)} → <b style={{ color: "var(--text-dim)" }}>{fmtNum(b.value * (1 + (deltas[b.label] ?? 0) / 100))}</b></div>
                </div>
              ))}
            </div>
            <div className="card">
              <div className="card-title">Baseline vs scenario</div>
              <div className="card-sub">Faint bar = today · glowing bar = simulated</div>
              {base.map((b, i) => {
                const s = scenario[i];
                const up = s.value >= b.value;
                return (
                  <div key={b.label} style={{ padding: "9px 0" }}>
                    <div className="row-between" style={{ fontSize: 12.5, marginBottom: 5 }}>
                      <span style={{ fontWeight: 600 }}>{b.label}</span>
                      <span className="num">{fmtNum(b.value)} → {fmtNum(s.value)}</span>
                    </div>
                    <div style={{ position: "relative", height: 14, borderRadius: 7, background: "var(--tint)", overflow: "hidden" }}>
                      <div style={{ position: "absolute", inset: 0, width: `${(Math.abs(b.value) / maxV) * 100}%`, background: "var(--accent)", borderRadius: 7 }} />
                      <div style={{ position: "absolute", top: 2, bottom: 2, width: `${Math.max((Math.abs(s.value) / maxV) * 100, 2)}%`, background: up ? "linear-gradient(90deg,#34d399,#22d3ee)" : "linear-gradient(90deg,#f87171,#fbbf24)", borderRadius: 7, transition: "width 0.5s cubic-bezier(0.22,1,0.36,1)", boxShadow: `0 0 14px ${up ? "rgba(52,211,153,0.5)" : "rgba(248,113,113,0.5)"}` }} />
                    </div>
                  </div>
                );
              })}
              <button className="btn sm ghost" style={{ marginTop: 12 }} onClick={() => setDeltas({})}>Reset all</button>
            </div>
          </div>
        </React.Fragment>
      )}
      {base.length > 0 && (
        <div className="card section-gap">
          <div className="card-title">Save & compare scenarios</div>
          <div className="card-sub">Save the current simulation, then compare every saved scenario side by side</div>
          <div className="row" style={{ marginTop: 10 }}>
            <input className="fld" style={{ flex: 1, minWidth: 200, maxWidth: 320 }} placeholder="Scenario name (e.g. Q1 growth push)" value={scenName} onChange={(e: any) => setScenName(e.target.value)} />
            <button className="btn primary" disabled={!scenName.trim() || !Object.values(deltas).some((v) => v !== 0)} onClick={async () => {
              try {
                await post("/api/scenarios", { name: scenName.trim(), dataset_id: ds, deltas });
                const r = await api("/api/scenarios");
                setSavedScen((r.scenarios || []).filter((s: any) => s.dataset_id === ds));
                setScenName("");
                props.toast("Scenario saved", "success");
              } catch (e: any) { props.toast(e.message, "error"); }
            }}><Icon name="check" size={13} /> Save current scenario</button>
          </div>
          {savedScen.length > 0 && (
            <div style={{ marginTop: 14, overflowX: "auto" }}>
              <table className="tbl">
                <thead>
                  <tr><th>Group</th><th className="num">Baseline</th>{savedScen.map((s: any) => <th key={s.id} className="num">{s.name}<button className="btn sm danger" style={{ marginLeft: 6 }} onClick={async () => {
                    try { const r = await api(`/api/scenarios/${s.id}`, { method: "DELETE" }); setSavedScen((r.scenarios || []).filter((x: any) => x.dataset_id === ds)); }
                    catch (e: any) { props.toast(e.message, "error"); }
                  }}>✕</button></th>)}</tr>
                </thead>
                <tbody>
                  {base.map((b) => (
                    <tr key={b.label}>
                      <td style={{ fontWeight: 600 }}>{b.label}</td>
                      <td className="num">{fmtNum(b.value)}</td>
                      {savedScen.map((s: any) => <td key={s.id} className="num" style={{ color: (s.deltas[b.label] ?? 0) >= 0 ? "var(--good)" : "var(--bad)" }}>{fmtNum(b.value * (1 + (s.deltas[b.label] ?? 0) / 100))}</td>)}
                    </tr>
                  ))}
                  <tr>
                    <td style={{ fontWeight: 700 }}>Total</td>
                    <td className="num" style={{ fontWeight: 700 }}>{fmtNum(baseTotal)}</td>
                    {savedScen.map((s: any) => {
                      const t = base.reduce((a, b) => a + b.value * (1 + (s.deltas[b.label] ?? 0) / 100), 0);
                      const dd = t - baseTotal;
                      return <td key={s.id} className="num" style={{ fontWeight: 700, color: dd >= 0 ? "var(--good)" : "var(--bad)" }}>{dd >= 0 ? "+" : ""}{fmtNum(dd)}</td>;
                    })}
                  </tr>
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
      {!base.length && <div className="empty section-gap card"><div className="em-icon"><Icon name="sliders" size={38} /></div>Choose a dataset with a gold layer to simulate scenarios</div>}
    </div>
  );
}

// ---------------------------------------------------------------- reports

function ReportsView(props: ViewProps) {
  const [busy, setBusy] = useState("");
  if (props.datasets.length === 0) return <EmptyDatasets />;

  const download = (format: string) => {
    setBusy(format);
    window.open(`/api/report/all?format=${format}`, "_blank");
    setTimeout(() => setBusy(""), 2000);
    props.toast(`Combined ${format.toUpperCase()} report generated — check your downloads`, "success");
  };

  return (
    <div className="stagger">
      <div className="card">
        <div className="row" style={{ gap: 12 }}>
          <div className="ml-tile"><Icon name="filetext" size={14} /></div>
          <div>
            <div className="card-title" style={{ fontSize: 14 }}>Reports — one combined report, all datasets</div>
            <div className="card-sub" style={{ marginBottom: 0 }}>A single executive PDF or Excel workbook covering every dataset — overview, per-dataset summary, data and quality checks.</div>
          </div>
        </div>
      </div>
      <div className="card section-gap" style={{ textAlign: "center" }}>
        <div className="card-title">Download report as</div>
        <div className="card-sub">Covers all {props.datasets.length} dataset{props.datasets.length === 1 ? "" : "s"} in one file</div>
        <div style={{ display: "flex", gap: 14, justifyContent: "center", marginTop: 16, flexWrap: "wrap" }}>
          <button className="btn primary" style={{ padding: "13px 30px", fontSize: 14 }} disabled={busy !== ""} onClick={() => download("pdf")}>
            {busy === "pdf" ? <span className="spin"><Icon name="loader" size={14} /></span> : <Icon name="filetext" size={14} />} Download as PDF
          </button>
          <button className="btn" style={{ padding: "13px 30px", fontSize: 14 }} disabled={busy !== ""} onClick={() => download("excel")}>
            {busy === "excel" ? <span className="spin"><Icon name="loader" size={14} /></span> : <Icon name="table" size={14} />} Download as Excel
          </button>
        </div>
        <div style={{ fontSize: 11.5, color: "var(--text-faint)", marginTop: 12 }}>Uses the best available layer (gold, then silver, then bronze) and the latest quality checks</div>
      </div>
      <div className="card section-gap">
        <div className="card-title" style={{ marginBottom: 2 }}>Included datasets</div>
        <div className="card-sub" style={{ marginBottom: 8 }}>{props.datasets.length} dataset{props.datasets.length === 1 ? "" : "s"}</div>
        {props.datasets.map((d: any, i: number) => (
          <div key={d.id} className="enter" style={{ display: "flex", alignItems: "center", gap: 12, padding: "10px 0", borderBottom: i < props.datasets.length - 1 ? "1px solid var(--tint)" : "none", animationDelay: `${i * 40}ms` }}>
            <div className="ml-tile"><Icon name="database" size={13} /></div>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontSize: 13, fontWeight: 700 }}>{d.name}</div>
            </div>
            <div style={{ fontSize: 11.5, color: "var(--text-faint)" }}>{fmtNum(d.rows)} rows</div>
          </div>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- admin

function AdminView(props: { admin: AdminState | null; setAdmin: (a: AdminState) => void; toast: (m: string, t?: string) => void; canManage: boolean }) {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState("Analyst");
  const [teams, setTeams] = useState<string[]>([]);
  const [mail, setMail] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const TEAM_OPTIONS = ["sales", "crm", "inventory", "finance"];

  useEffect(() => { api("/api/admin/email").then(setMail).catch(() => {}); }, []);

  const saveUsers = (users: any[]) => {
    if (props.admin) props.setAdmin({ ...props.admin, users });
  };

  const toggleTeam = (list: string[], t: string) => (list.includes(t) ? list.filter((x) => x !== t) : [...list, t]);

  const upsert = async () => {
    if (!email.trim()) return;
    setBusy(true);
    try { const r = await post("/api/admin/users", { email: email.trim(), name: name.trim(), role, teams }); saveUsers(r.users); props.toast(`${email} is now ${role}${teams.length ? " · teams: " + teams.join(", ") : ""}`, "success"); setEmail(""); setName(""); setTeams([]); }
    catch (e: any) { props.toast(e.message, "error"); }
    setBusy(false);
  };

  const changeRole = async (u: any, newRole: string, newTeams?: string[]) => {
    try { const r = await post("/api/admin/users", { email: u.email, name: u.name, role: newRole, teams: newTeams !== undefined ? newTeams : u.teams }); saveUsers(r.users); props.toast(`${u.name || u.email} → ${newRole}`, "success"); }
    catch (e: any) { props.toast(e.message, "error"); }
  };

  const changeTeams = async (u: any, newTeams: string[]) => {
    try { const r = await post("/api/admin/users", { email: u.email, name: u.name, role: u.role, teams: newTeams }); saveUsers(r.users); }
    catch (e: any) { props.toast(e.message, "error"); }
  };

  const flushOutbox = async () => {
    try { const r = await post("/api/admin/email/flush", {}); props.toast(r.ok ? `Delivered ${r.sent} queued email(s) — ${r.queued} left` : r.detail, r.ok ? "success" : "warn"); api("/api/admin/email").then(setMail).catch(() => {}); }
    catch (e: any) { props.toast(e.message, "error"); }
  };

  const [contacts, setContacts] = useState<any[]>([]);
  const [mEmail, setMEmail] = useState("");
  const [mName, setMName] = useState("");
  const [mTeams, setMTeams] = useState<string[]>([]);

  useEffect(() => { api("/api/admin/mail").then((r) => setContacts(r.contacts || [])).catch(() => {}); }, []);

  const saveContact = async () => {
    if (!mEmail.trim()) return;
    setBusy(true);
    try { const r = await post("/api/admin/mail", { email: mEmail.trim(), name: mName.trim(), teams: mTeams }); setContacts(r.contacts || []); props.toast(`${mEmail} receives ${mTeams.length ? mTeams.join(", ") : "no"} request emails`, "success"); setMEmail(""); setMName(""); setMTeams([]); }
    catch (e: any) { props.toast(e.message, "error"); }
    setBusy(false);
  };

  const removeContact = async (emailAddr: string) => {
    try { const r = await api(`/api/admin/mail/${encodeURIComponent(emailAddr)}`, { method: "DELETE" }); setContacts(r.contacts || []); props.toast("Mail contact removed"); }
    catch (e: any) { props.toast(e.message, "error"); }
  };

  const removeUser = async (emailAddr: string) => {
    try { const r = await api(`/api/admin/users/${encodeURIComponent(emailAddr)}`, { method: "DELETE" }); saveUsers(r.users); props.toast("User removed"); }
    catch (e: any) { props.toast(e.message, "error"); }
  };

  if (!props.admin) return <div className="card"><div className="skeleton" style={{ height: 200 }} /></div>;
  const capabilities = Array.from(new Set(Object.values(props.admin.roles).flat()));

  return (
    <div className="stagger">
      <div className="two-col">
        <div className="card">
          <div className="card-title">Users & roles</div>
          <div className="card-sub">{props.admin.users.length} user{props.admin.users.length === 1 ? "" : "s"}</div>
          <div style={{ marginTop: 4 }}>
            {props.admin.users.map((u: any, i: number) => {
              const uTeams = u.teams === undefined || u.teams === null ? TEAM_OPTIONS : u.teams;
              return (
              <div key={u.email} className="enter" style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap", padding: "12px 0", borderBottom: "1px solid var(--tint)", animationDelay: `${i * 40}ms` }}>
                <div style={{ flex: "1 1 180px", minWidth: 140 }}>
                  <div style={{ fontWeight: 600, fontSize: 12.5, wordBreak: "break-word" }}>{u.name || u.email.split("@")[0]}</div>
                  <div style={{ fontSize: 11, color: "var(--text-faint)", wordBreak: "break-word" }}>{u.email}</div>
                </div>
                <select className="fld" value={u.role} disabled={!props.canManage} onChange={(e: any) => changeRole(u, e.target.value)} style={{ width: 122, margin: 0, flex: "0 0 auto", padding: "8px 12px" }}>
                  {Object.keys(props.admin.roles).map((r) => <option key={r} value={r}>{r}</option>)}
                </select>
                <div style={{ display: "flex", gap: 5, flexWrap: "wrap", flex: "0 1 auto" }}>
                  {TEAM_OPTIONS.map((t) => (
                    <button key={t} className={"tpill" + (uTeams.includes(t) ? " on" : "")} disabled={!props.canManage}
                            title={uTeams.includes(t) ? "Can open the " + t + " module" : "No access to " + t}
                            onClick={() => changeTeams(u, toggleTeam(uTeams, t))}>
                      {t}
                    </button>
                  ))}
                </div>
                {props.canManage && <button className="btn sm danger" style={{ flex: "0 0 auto" }} onClick={() => removeUser(u.email)}>✕</button>}
              </div>
            ); })}
          </div>
          {props.canManage ? (
            <div style={{ marginTop: 18, paddingTop: 16, borderTop: "1px solid var(--border)" }}>
              <div className="card-title" style={{ fontSize: 13 }}>Add or update a user</div>
              <div className="row" style={{ marginTop: 10 }}>
                <input className="fld" style={{ flex: 1, minWidth: 180 }} placeholder="email@company.com" value={email} onChange={(e: any) => setEmail(e.target.value)} />
                <input className="fld" style={{ minWidth: 120, maxWidth: 160 }} placeholder="Name" value={name} onChange={(e: any) => setName(e.target.value)} />
                <select className="fld" value={role} onChange={(e: any) => setRole(e.target.value)} style={{ width: 110 }}>
                  {Object.keys(props.admin.roles).map((r) => <option key={r} value={r}>{r}</option>)}
                </select>
                <button className="btn primary" disabled={!email.trim() || busy} onClick={upsert}>Save</button>
              </div>
              <div className="row" style={{ marginTop: 10, gap: 5, flexWrap: "wrap", alignItems: "center" }}>
                <span style={{ fontSize: 11.5, color: "var(--text-faint)", marginRight: 4 }}>Access to modules:</span>
                {TEAM_OPTIONS.map((t) => (
                  <button key={t} className={"tpill" + (teams.includes(t) ? " on" : "")} onClick={() => setTeams(toggleTeam(teams, t))}>
                    {t}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div style={{ marginTop: 14, fontSize: 12, color: "var(--text-faint)" }}>Only Admins can manage users.</div>
          )}
        </div>
        <div className="card">
          <div className="card-title">Permission matrix</div>
          <div className="card-sub">What each role can do across the platform</div>
          <table className="tbl role-matrix">
            <thead><tr><th>Capability</th>{Object.keys(props.admin.roles).map((r) => <th key={r} style={{ textAlign: "center" }}>{r}</th>)}</tr></thead>
            <tbody>
              {capabilities.map((cap, i) => (
                <tr key={cap} className="enter" style={{ animationDelay: `${i * 30}ms` }}>
                  <td style={{ textTransform: "capitalize", fontSize: 12.5 }}>{cap}</td>
                  {Object.keys(props.admin.roles).map((r) => (
                    <td key={r} style={{ textAlign: "center" }}>{props.admin.roles[r].includes(cap) ? <span style={{ color: "var(--good)", fontWeight: 700 }}>✓</span> : <span style={{ color: "var(--text-faint)" }}>·</span>}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div className="card section-gap">
        <div className="row-between">
          <div>
            <div className="card-title">Request email routing</div>
            <div className="card-sub">Who receives the request email when someone clicks Accept — the sender is whoever accepted it</div>
          </div>
          <span className="pill accent">{contacts.length} contact{contacts.length === 1 ? "" : "s"}</span>
        </div>
        {contacts.length === 0 ? (
          <div style={{ marginTop: 10, fontSize: 12.5, color: "var(--text-faint)" }}>No mail contacts yet — accepted requests fall back to assigned app users.</div>
        ) : (
          <div style={{ marginTop: 10 }}>
            {contacts.map((c: any, i: number) => (
              <div key={c.email} className="enter" style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap", padding: "12px 0", borderBottom: "1px solid var(--tint)", animationDelay: `${i * 40}ms` }}>
                <div style={{ flex: "1 1 180px", minWidth: 140 }}>
                  <div style={{ fontWeight: 600, fontSize: 12.5, wordBreak: "break-word" }}>{c.name || c.email.split("@")[0]}</div>
                  <div style={{ fontSize: 11, color: "var(--text-faint)", wordBreak: "break-word" }}>{c.email}</div>
                </div>
                <div style={{ display: "flex", gap: 5, flexWrap: "wrap", flex: "0 1 auto" }}>
                  {TEAM_OPTIONS.map((t) => (
                    <span key={t} className={"tpill" + ((c.teams || []).includes(t) ? " on" : "")}>{t}</span>
                  ))}
                </div>
                {props.canManage && <button className="btn sm danger" style={{ flex: "0 0 auto" }} onClick={() => removeContact(c.email)}>✕</button>}
              </div>
            ))}
          </div>
        )}
        {props.canManage && (
          <div style={{ marginTop: 16, paddingTop: 16, borderTop: "1px solid var(--border)" }}>
            <div className="card-title" style={{ fontSize: 13 }}>Add or update a mail contact</div>
            <div className="row" style={{ marginTop: 10 }}>
              <input className="fld" style={{ flex: 1, minWidth: 180 }} placeholder="teammate@company.com" value={mEmail} onChange={(e: any) => setMEmail(e.target.value)} />
              <input className="fld" style={{ minWidth: 120, maxWidth: 160 }} placeholder="Name" value={mName} onChange={(e: any) => setMName(e.target.value)} />
              <button className="btn primary" disabled={!mEmail.trim() || busy} onClick={saveContact}>Save</button>
            </div>
            <div className="row" style={{ marginTop: 10, gap: 5, flexWrap: "wrap", alignItems: "center" }}>
              <span style={{ fontSize: 11.5, color: "var(--text-faint)", marginRight: 4 }}>Receives requests for:</span>
              {TEAM_OPTIONS.map((t) => (
                <button key={t} className={"tpill" + (mTeams.includes(t) ? " on" : "")} onClick={() => setMTeams(toggleTeam(mTeams, t))}>{t}</button>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- mount
const root = ReactDOM.createRoot(document.getElementById("root") as HTMLElement);
root.render(<App />);
