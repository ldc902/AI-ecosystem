import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import {
  Activity, ArrowDown, ArrowDownRight, ArrowRight, ArrowUp, Bot, Boxes, Check, CheckCircle2,
  ChevronRight, CircleHelp, Cpu, GitBranch, KeyRound, LayoutDashboard,
  LoaderCircle, LockKeyhole, Network, Plus, RefreshCw, Rocket, Server,
  Settings2, ShieldCheck, Sparkles, Trash2, Workflow, X, Zap, Eye, EyeOff, Copy
} from "lucide-react";
import { api, getAppKey, saveAppKey, type Agent, type Metrics, type Provider, type Run } from "./api";

type Tab = "overview" | "providers" | "api-keys" | "agents" | "workspace" | "runs";
const emptyMetrics: Metrics = { providers: 0, configured_providers: 0, agents: 0, runs: 0 };

function Status({ good, children }: { good: boolean; children: ReactNode }) {
  return <span className={"status " + (good ? "status-good" : "status-muted")}><i />{children}</span>;
}
function PageTitle({ eyebrow, title, description, action }: {
  eyebrow: string; title: string; description: string; action?: ReactNode;
}) {
  return <div className="page-title"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{description}</p></div>{action}</div>;
}
function Empty({ icon, title, detail, action }: { icon: ReactNode; title: string; detail: string; action?: ReactNode }) {
  return <div className="empty-state"><div className="empty-icon">{icon}</div><h3>{title}</h3><p>{detail}</p>{action}</div>;
}
function StatCard({ label, value, helper, icon }: { label: string; value: string | number; helper: string; icon: ReactNode }) {
  return <div className="stat-card"><div className="stat-top"><span>{label}</span><span className="stat-icon">{icon}</span></div><div className="stat-value">{value}</div><div className="stat-helper">{helper}</div></div>;
}

function ProviderCard({ provider, onSave, onDelete }: {
  provider: Provider;
  onSave: (id: string, body: { api_base: string | null; api_key?: string; enabled: boolean }) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
}) {
  const [base, setBase] = useState(provider.api_base ?? "");
  const [secret, setSecret] = useState("");
  const [enabled, setEnabled] = useState(provider.enabled);
  const [saving, setSaving] = useState(false);
  const [localError, setLocalError] = useState("");
  useEffect(() => { setBase(provider.api_base ?? ""); setSecret(""); setEnabled(provider.enabled); }, [provider]);
  const submit = async () => {
    setSaving(true); setLocalError("");
    try {
      const body: { api_base: string | null; api_key?: string; enabled: boolean } = { api_base: base.trim() || null, enabled };
      if (secret.trim()) body.api_key = secret.trim();
      await onSave(provider.id, body);
      setSecret("");
    } catch (error) { setLocalError(error instanceof Error ? error.message : "Could not save provider."); }
    finally { setSaving(false); }
  };
  const remove = async () => {
    try { await onDelete(provider.id); }
    catch (error) { setLocalError(error instanceof Error ? error.message : "Could not remove provider."); }
  };
  return <div className="provider-card">
    <div className="provider-head">
      <div className="provider-mark"><Server size={19} /></div>
      <div className="provider-identity"><strong>{provider.name}</strong><span>Provider prefix: {provider.provider_type}</span></div>
      <Status good={provider.enabled && (provider.has_api_key || provider.provider_type === "ollama")}>
        {provider.has_api_key ? "Key saved" : provider.provider_type === "ollama" ? "Local endpoint" : "Needs setup"}
      </Status>
    </div>
    <label className="field-label">API base URL</label>
    <input value={base} onChange={event => setBase(event.target.value)} placeholder="https://api.example.com/v1" />
    <label className="field-label">API key</label>
    <input type="password" autoComplete="new-password" value={secret} onChange={event => setSecret(event.target.value)} placeholder={provider.has_api_key ? "Saved — enter a new key to replace" : provider.provider_type === "ollama" ? "Not required for local Ollama" : "Paste provider API key"} />
    <small className="field-help">{provider.has_api_key ? "Leave blank to keep the saved key. A new value replaces it." : "Enter the provider API key here. It is encrypted before being stored."}</small>
    {provider.provider_type === "meta_llama" && <small className="field-help">Meta's first-party Llama API has been retired. Use an active host such as Groq or Together AI for Llama models, or enter your own compatible endpoint here.</small>}
    <div className="provider-actions"><label className="switch-label"><input type="checkbox" checked={enabled} onChange={event => setEnabled(event.target.checked)} /><span>Enabled</span></label><div className="button-row"><button className="button button-secondary button-small" onClick={remove} title="Remove provider"><Trash2 size={14} /></button><button className="button button-primary button-small" disabled={saving} onClick={submit}>{saving ? <LoaderCircle className="spin" size={14} /> : <Check size={14} />} Save</button></div></div>
    {localError && <div className="inline-error">{localError}</div>}
  </div>;
}

function AgentCard({ agent, providerName, onToggle, onDelete, onEdit }: {
  agent: Agent; providerName?: string; onToggle: (agent: Agent) => void; onDelete: (id: string) => void; onEdit: (agent: Agent) => void;
}) {
  const [providerPrefix, ...modelParts] = agent.model.split("/");
  const modelId = modelParts.join("/");
  return <div className="agent-card">
    <div className="agent-card-top"><div className="agent-avatar"><Bot size={20} /></div><Status good={agent.enabled}>{agent.enabled ? "Active" : "Paused"}</Status></div>
    <h3>{agent.name}</h3><div className="agent-role">{agent.role}</div><p>{agent.description || "No description added yet."}</p>
    <div className="model-chip"><Cpu size={13} /><span><small>PROVIDER</small><strong>{providerName ?? providerPrefix} ({providerPrefix})</strong></span><span><small>MODEL ID</small><strong>{modelId}</strong></span></div>
    <div className="agent-card-foot"><div className="agent-card-actions"><button className="text-button" onClick={() => onEdit(agent)}>Edit</button><button className="text-button" onClick={() => onToggle(agent)}>{agent.enabled ? "Pause agent" : "Enable agent"}</button></div><button className="icon-button danger" onClick={() => onDelete(agent.id)} aria-label="Delete agent"><Trash2 size={16} /></button></div>
  </div>;
}

function App() {
  const [tab, setTab] = useState<Tab>("overview");
  const [providers, setProviders] = useState<Provider[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [metrics, setMetrics] = useState<Metrics>(emptyMetrics);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [appKey, setAppKey] = useState(getAppKey());
  const [keyOpen, setKeyOpen] = useState(false);
  const [keyError, setKeyError] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async (quiet = false) => {
    if (quiet) setRefreshing(true); else setLoading(true);
    setError("");
    try {
      const [providerData, agentData, runData, metricData] = await Promise.all([
        api.providers(), api.agents(), api.runs(), api.metrics()
      ]);
      setProviders(providerData); setAgents(agentData); setRuns(runData); setMetrics(metricData);
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Unable to reach the API.");
    } finally { setLoading(false); setRefreshing(false); }
  }, []);

  useEffect(() => { void load(); }, [load]);
  const activeAgents = useMemo(() => agents.filter(agent => agent.enabled), [agents]);
  const configuredProviders = useMemo(() => providers.filter(provider => provider.enabled && (provider.has_api_key || provider.provider_type === "ollama")), [providers]);

  const saveKey = async (event: FormEvent) => {
    event.preventDefault();
    const previousKey = getAppKey();
    saveAppKey(appKey);
    setKeyError("");
    try {
      // Health is intentionally public; use a protected endpoint to verify the access key.
      await api.metrics();
      await load(true);
      setKeyOpen(false);
      setNotice("Application key saved for this browser session.");
    } catch (issue) {
      saveAppKey(previousKey);
      setAppKey(previousKey);
      setKeyError(issue instanceof Error ? issue.message : "Key check failed.");
    }
  };
  const flash = (message: string) => { setNotice(message); window.setTimeout(() => setNotice(""), 3200); };
  const saveProvider = async (id: string, body: { api_base: string | null; api_key?: string; enabled: boolean }) => {
    await api.updateProvider(id, body); await load(true); flash("Provider settings saved.");
  };
  const saveProviderKey = async (id: string, api_key: string) => {
    await api.updateProvider(id, { api_key });
    await load(true);
    flash("API key saved.");
  };
  const deleteProvider = async (id: string) => {
    if (!window.confirm("Remove this provider configuration? Agents using it will no longer be able to run.")) return;
    await api.deleteProvider(id);
    await load(true); flash("Provider removed.");
  };
  const saveAgent = async (agent: Agent) => {
    await api.updateAgent(agent.id, { enabled: !agent.enabled }); await load(true);
  };
  const removeAgent = async (id: string) => {
    if (!window.confirm("Delete this agent? Existing run history will remain.")) return;
    await api.deleteAgent(id); await load(true); flash("Agent deleted.");
  };
  const nav = [
    { id: "overview" as const, label: "Overview", icon: LayoutDashboard },
    { id: "providers" as const, label: "Providers", icon: Boxes, count: providers.length },
    { id: "api-keys" as const, label: "API keys", icon: KeyRound, count: providers.filter(provider => provider.has_api_key).length },
    { id: "agents" as const, label: "Agents", icon: Bot, count: agents.length },
    { id: "workspace" as const, label: "Workspace", icon: Workflow },
    { id: "runs" as const, label: "Run history", icon: Activity }
  ];

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-symbol"><Network size={21} /></div><div><strong>AI Ecosystem</strong><span>CONNECTED INTELLIGENCE</span></div></div>
      <div className="workspace-label">WORKSPACE</div>
      <nav>{nav.map(item => {
        const Icon = item.icon;
        return <button key={item.id} className={"nav-item " + (tab === item.id ? "nav-active" : "")} onClick={() => setTab(item.id)}><Icon size={17} /><span>{item.label}</span>{item.count !== undefined && <small>{item.count}</small>}</button>;
      })}</nav>
      <div className="sidebar-bottom">
        <div className="connection-card"><div className="connection-title"><span className="pulse-dot" /> PLATFORM STATUS</div><strong>{error ? "Connection issue" : "Workspace ready"}</strong><p>{error ? "API unavailable or access denied." : configuredProviders.length + " provider connections configured"}</p></div>
        <button className="nav-item" onClick={() => setKeyOpen(!keyOpen)}><Settings2 size={17} /><span>Access settings</span></button>
        <div className="sidebar-version"><span>AI ECOSYSTEM</span><span>v0.2.0 · SELF-HOSTED</span></div>
      </div>
    </aside>

    <main className="main-shell">
      <header className="topbar">
        <div className="crumb"><span>Workspace</span><ChevronRight size={14} /><strong>{nav.find(item => item.id === tab)?.label}</strong></div>
        <div className="top-actions"><div className={"live-indicator " + (loading || refreshing ? "checking" : error ? "offline" : "online")} role="status" aria-live="polite"><span />{loading ? "Checking API" : error ? "API offline" : refreshing ? "Refreshing API" : "API connected"}</div><button className="button button-quiet button-small" onClick={() => void load(true)} disabled={refreshing}>{refreshing ? <LoaderCircle className="spin" size={15} /> : <RefreshCw size={15} />} Refresh</button><button className="icon-button top-key" onClick={() => setKeyOpen(!keyOpen)} aria-label="Access settings"><KeyRound size={17} /></button></div>
      </header>

      {keyOpen && <form className="key-panel" onSubmit={saveKey}><div><LockKeyhole size={18} /><div><strong>Application access key</strong><p>Only needed when APP_API_KEY is configured on the server. Kept in this browser tab's session storage.</p></div></div><input type="password" value={appKey} onChange={event => setAppKey(event.target.value)} placeholder="Enter application API key" /><button className="button button-primary button-small" type="submit">Save key</button>{keyError && <span className="inline-error">{keyError}</span>}</form>}

      {error && <div className="alert alert-error"><CircleHelp size={17} /><span>{error}</span><button onClick={() => void load()}><RefreshCw size={14} /> Retry</button></div>}
      {notice && <div className="toast"><CheckCircle2 size={16} />{notice}</div>}

      <div className="page-content">
        {loading ? <div className="loading-state"><LoaderCircle className="spin" size={25} /><span>Connecting to your AI workspace…</span></div> : <>
          {tab === "overview" && <Overview metrics={metrics} providers={providers} agents={agents} runs={runs} onNavigate={setTab} />}
          {tab === "providers" && <ProvidersPage providers={providers} onSave={saveProvider} onDelete={deleteProvider} onCreated={async () => { await load(true); flash("Provider added."); }} />}
          {tab === "api-keys" && <APIKeysPage providers={providers} onSaveKey={saveProviderKey} />}
          {tab === "agents" && <AgentsPage agents={agents} providers={providers} onSaveKey={saveProviderKey} onCreated={async () => { await load(true); flash("Agent created."); }} onToggle={saveAgent} onDelete={removeAgent} />}
          {tab === "workspace" && <WorkspacePage agents={activeAgents} providers={configuredProviders} onRun={async body => { const created = await api.run(body); await load(true); setTab("runs"); flash("Run " + created.status + "."); }} />}
          {tab === "runs" && <RunsPage runs={runs} />}
        </>}
      </div>
      <footer className="footer"><span>AI Ecosystem · Multi-agent orchestration</span><span><ShieldCheck size={13} /> Provider credentials stay server-side</span></footer>
    </main>
  </div>;
}

function Overview({ metrics, providers, agents, runs, onNavigate }: {
  metrics: Metrics; providers: Provider[]; agents: Agent[]; runs: Run[]; onNavigate: (tab: Tab) => void;
}) {
  const ready = providers.filter(provider => provider.enabled && (provider.has_api_key || provider.provider_type === "ollama"));
  return <>
    <PageTitle eyebrow="SYSTEM OVERVIEW" title="Your AI network" description="A connected workspace for models, agents, and collaborative execution." action={<button className="button button-primary" onClick={() => onNavigate("workspace")}><Sparkles size={16} /> New run <ArrowRight size={15} /></button>} />
    <div className="stat-grid">
      <StatCard label="Provider connections" value={ready.length + " / " + metrics.providers} helper="Configured and enabled" icon={<Boxes size={18} />} />
      <StatCard label="Active agents" value={agents.filter(agent => agent.enabled).length} helper={agents.length + " defined in your workspace"} icon={<Bot size={18} />} />
      <StatCard label="Total executions" value={metrics.runs} helper="Persisted multi-agent runs" icon={<Activity size={18} />} />
      <StatCard label="Agent capacity" value={agents.filter(agent => agent.enabled).length ? "Ready" : "Set up"} helper="Up to 12 agents per run" icon={<Zap size={18} />} />
    </div>
    <div className="overview-grid">
      <section className="panel network-panel">
        <div className="panel-heading"><div><div className="eyebrow">LIVE TOPOLOGY</div><h2>Connected ecosystem</h2></div><Status good={ready.length > 0}>{ready.length} ready</Status></div>
        <div className="topology">
          <div className="topology-core"><div className="core-orbit"><Network size={27} /></div><strong>ORCHESTRATOR</strong><span>Task coordination</span></div>
          <div className="topology-lines"><div /><div /><div /><div /></div>
          <div className="topology-nodes">{(ready.length ? ready.slice(0, 4) : providers.slice(0, 4)).map(provider => <div className="topology-node" key={provider.id}><span className="node-dot" /><strong>{provider.name}</strong><small>{provider.provider_type}</small></div>)}</div>
          <div className="topology-caption"><GitBranch size={14} /> Provider adapters · Model routing · Shared execution traces</div>
        </div>
        <div className="panel-bottom-link"><span>Agent network</span><strong>{agents.filter(agent => agent.enabled).length} active specialists</strong><button className="text-button" onClick={() => onNavigate("agents")}>Manage agents <ArrowRight size={14} /></button></div>
      </section>
      <section className="panel activity-panel">
        <div className="panel-heading"><div><div className="eyebrow">RECENT ACTIVITY</div><h2>Latest runs</h2></div><button className="text-button" onClick={() => onNavigate("runs")}>View all <ArrowRight size={14} /></button></div>
        {runs.length ? <div className="activity-list">{runs.slice(0, 5).map(run => <div className="activity-item" key={run.id}><div className={"activity-icon " + (run.status === "completed" ? "success" : "muted")}><Activity size={16} /></div><div className="activity-copy"><strong>{run.prompt}</strong><span>{run.strategy} · {run.steps.length} agent steps</span></div><Status good={run.status === "completed"}>{run.status}</Status></div>)}</div> : <Empty icon={<Activity size={22} />} title="No runs yet" detail="Your first multi-agent task will appear here." action={<button className="text-button" onClick={() => onNavigate("workspace")}>Start a run <ArrowRight size={14} /></button>} />}
      </section>
    </div>
    <section className="setup-strip"><div className="setup-icon"><Rocket size={20} /></div><div><strong>Build your first agent workflow</strong><p>Connect a provider, create specialist agents, then let them collaborate on a task.</p></div><div className="setup-actions"><button className="button button-secondary button-small" onClick={() => onNavigate("providers")}>Connect provider <ArrowDownRight size={14} /></button><button className="button button-primary button-small" onClick={() => onNavigate("agents")}>Create agent <Plus size={14} /></button></div></section>
  </>;
}

function ProvidersPage({ providers, onSave, onDelete, onCreated }: {
  providers: Provider[];
  onSave: (id: string, body: { api_base: string | null; api_key?: string; enabled: boolean }) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
  onCreated: () => Promise<void>;
}) {
  const [name, setName] = useState("");
  const [secret, setSecret] = useState("");
  const [base, setBase] = useState("");
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");
  const submit = async (event: FormEvent) => {
    event.preventDefault(); setAdding(true); setError("");
    try {
      await api.createProvider({ name, api_key: secret.trim() || undefined, api_base: base || null });
      setName(""); setSecret(""); setBase(""); await onCreated();
    } catch (issue) { setError(issue instanceof Error ? issue.message : "Could not add provider."); }
    finally { setAdding(false); }
  };
  return <>
    <PageTitle eyebrow="MODEL CONNECTIVITY" title="Providers" description="Configure the services that host models. Select one provider separately from its upstream model ID in Agent settings." />
    <div className="section-intro"><div><strong>{providers.length} provider adapters</strong><span>Choose a provider in Agent settings; provider prefixes are added automatically.</span></div><div className="legend"><Status good>Configured</Status><Status good={false}>Needs setup</Status></div></div>
    {providers.length ? <div className="provider-grid">{providers.map(provider => <ProviderCard key={provider.id} provider={provider} onSave={onSave} onDelete={onDelete} />)}</div> : <Empty icon={<Boxes size={24} />} title="No providers yet" detail="Add a provider endpoint to give agents access to a model." />}
    <form className="panel add-provider" onSubmit={submit}><div className="panel-heading"><div><div className="eyebrow">EXTEND THE NETWORK</div><h2>Add provider</h2></div><Plus size={19} /></div><p className="panel-description">Connect a provider by entering its display name, API key, and optional API base URL. The provider prefix is generated from the display name. You can manage saved credentials in API keys.</p><div className="form-grid three"><div><label className="field-label">Display name</label><input required minLength={2} value={name} onChange={event => setName(event.target.value)} placeholder="Groq" /></div><div><label className="field-label">API key</label><input type="password" autoComplete="new-password" value={secret} onChange={event => setSecret(event.target.value)} placeholder="Paste provider API key" /></div><div><label className="field-label">API base URL</label><input value={base} onChange={event => setBase(event.target.value)} placeholder="https://host/v1" /></div></div>{error && <div className="inline-error">{error}</div>}<div className="form-footer"><span>The technical provider prefix is generated automatically from the display name.</span><button className="button button-primary button-small" disabled={adding}>{adding ? <LoaderCircle className="spin" size={14} /> : <Plus size={14} />} Add provider</button></div></form>
  </>;
}

function APIKeysPage({ providers, onSaveKey }: {
  providers: Provider[];
  onSaveKey: (providerId: string, key: string) => Promise<void>;
}) {
  const manageableProviders = providers.filter(provider => provider.provider_type !== "ollama");
  const [revealed, setRevealed] = useState<Record<string, string>>({});
  const [visible, setVisible] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState<string | null>(null);
  const [activeProvider, setActiveProvider] = useState<Provider | null>(null);
  const [draftKey, setDraftKey] = useState("");
  const [savingKey, setSavingKey] = useState(false);
  const [saveError, setSaveError] = useState("");

  const openKeyDialog = (provider: Provider) => {
    setActiveProvider(provider);
    setDraftKey("");
    setSaveError("");
  };

  const saveKey = async (event: FormEvent) => {
    event.preventDefault();
    if (!activeProvider || !draftKey.trim()) return;
    setSavingKey(true);
    setSaveError("");
    try {
      await onSaveKey(activeProvider.id, draftKey.trim());
      setActiveProvider(null);
      setDraftKey("");
    } catch (issue) {
      setSaveError(issue instanceof Error ? issue.message : "Could not save API key.");
    } finally {
      setSavingKey(false);
    }
  };

  const reveal = async (provider: Provider) => {
    if (visible[provider.id]) {
      setVisible(current => ({ ...current, [provider.id]: false }));
      return;
    }
    setBusy(provider.id);
    setError("");
    try {
      const value = revealed[provider.id] ?? (await api.providerApiKey(provider.id)).api_key;
      setRevealed(current => ({ ...current, [provider.id]: value }));
      setVisible(current => ({ ...current, [provider.id]: true }));
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : "Could not reveal API key.");
    } finally {
      setBusy(null);
    }
  };

  const copy = async (provider: Provider) => {
    setBusy(provider.id);
    setError("");
    setCopied(null);
    try {
      const value = revealed[provider.id] ?? (await api.providerApiKey(provider.id)).api_key;
      setRevealed(current => ({ ...current, [provider.id]: value }));
      if (!navigator.clipboard?.writeText) {
        setVisible(current => ({ ...current, [provider.id]: true }));
        throw new Error("Clipboard access is unavailable. Reveal the key and copy it manually.");
      }
      await navigator.clipboard.writeText(value);
      setCopied(provider.id);
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : "Could not copy API key.");
    } finally {
      setBusy(null);
    }
  };

  return <>
    <PageTitle eyebrow="CREDENTIAL VAULT" title="API keys" description="Add, replace, reveal, and copy provider credentials here. Keys remain encrypted until you reveal or copy them." />
    {error && <div className="alert alert-error"><CircleHelp size={17} /><span>{error}</span></div>}
    {manageableProviders.length ? <div className="api-key-grid">{manageableProviders.map(provider => <section className="panel api-key-card" key={provider.id}>
      <div className="provider-head"><div className="provider-mark"><KeyRound size={18} /></div><div className="provider-identity"><strong>{provider.name}</strong><span>{provider.provider_type}</span></div><Status good={provider.has_api_key}>{provider.has_api_key ? "Saved" : "Key required"}</Status></div>
      {provider.has_api_key ? <>
        <label className="field-label">Stored API key</label>
        {visible[provider.id] ? <input className="api-key-value" readOnly value={revealed[provider.id] ?? ""} aria-label={provider.name + " API key"} /> : <div className="api-key-masked">••••••••••••••••••••••••</div>}
        <div className="api-key-actions">
          <button type="button" className="button button-secondary button-small" onClick={() => void reveal(provider)} disabled={busy === provider.id}>{busy === provider.id ? <LoaderCircle className="spin" size={14} /> : visible[provider.id] ? <EyeOff size={14} /> : <Eye size={14} />}{visible[provider.id] ? "Hide" : "Reveal"}</button>
          <button type="button" className="button button-primary button-small" onClick={() => void copy(provider)} disabled={busy === provider.id}>{busy === provider.id ? <LoaderCircle className="spin" size={14} /> : <Copy size={14} />}{copied === provider.id ? "Copied" : "Copy key"}</button>
          <button type="button" className="text-button" onClick={() => openKeyDialog(provider)}>Replace key</button>
        </div>
      </> : <>
        <p className="panel-description">No API key saved for this provider. Add one to let Agents call its models.</p>
        <div className="api-key-actions"><button type="button" className="button button-primary button-small" onClick={() => openKeyDialog(provider)}><Plus size={14} /> Add API key</button></div>
      </>}
    </section>)}</div> : <Empty icon={<KeyRound size={24} />} title="No providers available for API keys" detail="Add a provider first. Local Ollama connections do not require an API key." />}
    <p className="api-key-footnote"><ShieldCheck size={14} /> API keys are encrypted at rest and only revealed on request.</p>
    {activeProvider && <div className="modal-backdrop" role="presentation">
      <form className="panel key-dialog" role="dialog" aria-modal="true" aria-labelledby="provider-key-title" onSubmit={saveKey}>
        <div className="panel-heading"><div><div className="eyebrow">PROVIDER CREDENTIAL</div><h2 id="provider-key-title">{activeProvider.has_api_key ? "Replace API key" : "Add API key"}</h2></div><button type="button" className="icon-button" onClick={() => { setActiveProvider(null); setDraftKey(""); }} aria-label="Close API key dialog"><X size={17} /></button></div>
        <p className="panel-description">Save the API key for {activeProvider.name}. It will be encrypted by the backend and used by Agents assigned to this provider.</p>
        <label className="field-label">API key</label>
        <input required type="password" autoComplete="new-password" value={draftKey} onChange={event => setDraftKey(event.target.value)} placeholder="Paste provider API key" />
        {saveError && <div className="inline-error">{saveError}</div>}
        <div className="form-footer"><button type="button" className="button button-secondary button-small" onClick={() => { setActiveProvider(null); setDraftKey(""); }}>Cancel</button><button className="button button-primary button-small" disabled={savingKey}>{savingKey ? <LoaderCircle className="spin" size={14} /> : <Check size={14} />} Save API key</button></div>
      </form>
    </div>}
  </>;
}

function AgentsPage({ agents, providers, onSaveKey, onCreated, onToggle, onDelete }: {
  agents: Agent[]; providers: Provider[]; onSaveKey: (providerId: string, key: string) => Promise<void>;
  onCreated: () => Promise<void>; onToggle: (agent: Agent) => void; onDelete: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [name, setName] = useState("Research analyst");
  const [role, setRole] = useState("Research");
  const [description, setDescription] = useState("Finds key facts, evaluates evidence, and identifies open questions.");
  const [providerType, setProviderType] = useState("openai");
  const [modelId, setModelId] = useState("");
  const [systemPrompt, setSystemPrompt] = useState("You are a careful research analyst. Separate verified facts from assumptions, state uncertainty, and provide a structured answer.");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [keyDialogProvider, setKeyDialogProvider] = useState<Provider | null>(null);
  const [providerKey, setProviderKey] = useState("");
  const [savingProviderKey, setSavingProviderKey] = useState(false);
  const [providerKeyError, setProviderKeyError] = useState("");
  const beginEdit = (agent: Agent) => {
    setEditingId(agent.id);
    setName(agent.name);
    setRole(agent.role);
    setDescription(agent.description);
    const [agentProvider, ...agentModelParts] = agent.model.split("/");
    setProviderType(agentProvider);
    setModelId(agentModelParts.join("/"));
    setSystemPrompt(agent.system_prompt);
    setError("");
    setOpen(true);
  };
  const startNew = () => {
    setEditingId(null);
    setName("Research analyst");
    setRole("Research");
    setDescription("Finds key facts, evaluates evidence, and identifies open questions.");
    setProviderType(providers.find(provider => provider.provider_type === "openai")?.provider_type ?? providers[0]?.provider_type ?? "openai");
    setModelId("");
    setSystemPrompt("You are a careful research analyst. Separate verified facts from assumptions, state uncertainty, and provide a structured answer.");
    setError("");
    setOpen(true);
  };
  const closeForm = () => { setOpen(false); setEditingId(null); };
  const submit = async (event: FormEvent) => {
    event.preventDefault(); setCreating(true); setError("");
    try {
      const isCreating = !editingId;
      const normalizedModelId = modelId.trim().replace(/^\/+|\/+$/g, "");
      if (!providerType) throw new Error("Select a provider.");
      if (!normalizedModelId) throw new Error("Enter a model ID.");
      if (normalizedModelId.toLowerCase().startsWith(providerType.toLowerCase() + "/")) {
        throw new Error("Enter only the model ID, without repeating the provider prefix.");
      }
      const model = providerType + "/" + normalizedModelId;
      const modelPrefix = providerType;
      const existingAgent = editingId ? agents.find(agent => agent.id === editingId) : undefined;
      const payload = { name, role, description, model, system_prompt: systemPrompt, enabled: existingAgent?.enabled ?? true };
      if (editingId) await api.updateAgent(editingId, payload);
      else await api.createAgent(payload);
      closeForm();
      await onCreated();
      if (isCreating) {
        const provider = providers.find(item => item.provider_type === modelPrefix);
        if (provider && provider.provider_type !== "ollama" && !provider.has_api_key) {
          setKeyDialogProvider(provider);
          setProviderKey("");
          setProviderKeyError("");
        }
      }
    } catch (issue) { setError(issue instanceof Error ? issue.message : "Could not save agent."); }
    finally { setCreating(false); }
  };
  const submitProviderKey = async (event: FormEvent) => {
    event.preventDefault();
    if (!keyDialogProvider || !providerKey.trim()) return;
    setSavingProviderKey(true);
    setProviderKeyError("");
    try {
      await onSaveKey(keyDialogProvider.id, providerKey.trim());
      setKeyDialogProvider(null);
      setProviderKey("");
    } catch (issue) {
      setProviderKeyError(issue instanceof Error ? issue.message : "Could not save API key.");
    } finally {
      setSavingProviderKey(false);
    }
  };
  return <>
    <PageTitle eyebrow="SPECIALIST WORKFORCE" title="Agents" description="Create focused AI specialists and assign each one the best model for its role." action={<button className="button button-primary" onClick={() => { if (open) closeForm(); else startNew(); }}>{open ? <X size={16} /> : <Plus size={16} />} {open ? "Close form" : "New agent"}</button>} />
    {keyDialogProvider && <div className="modal-backdrop" role="presentation">
      <form className="panel key-dialog" role="dialog" aria-modal="true" aria-labelledby="save-provider-key-title" onSubmit={submitProviderKey}>
        <div className="panel-heading"><div><div className="eyebrow">MODEL CREDENTIAL</div><h2 id="save-provider-key-title">{keyDialogProvider.has_api_key ? "Replace saved API key?" : "Save an API key?"}</h2></div><button type="button" className="icon-button" onClick={() => { setKeyDialogProvider(null); setProviderKey(""); }} aria-label="Close key dialog"><X size={17} /></button></div>
        <p className="panel-description">Save a key for {keyDialogProvider.name}. It will be encrypted and available from the API keys section in the sidebar. {keyDialogProvider.has_api_key ? "Saving will replace the current key." : "You can skip this and add a key later."}</p>
        <label className="field-label">API key</label>
        <input required type="password" autoComplete="new-password" value={providerKey} onChange={event => setProviderKey(event.target.value)} placeholder="Paste provider API key" />
        {providerKeyError && <div className="inline-error">{providerKeyError}</div>}
        <div className="form-footer"><button type="button" className="button button-secondary button-small" onClick={() => { setKeyDialogProvider(null); setProviderKey(""); }}>Not now</button><button className="button button-primary button-small" disabled={savingProviderKey}>{savingProviderKey ? <LoaderCircle className="spin" size={14} /> : <Check size={14} />} Save API key</button></div>
      </form>
    </div>}
    {open && <form className="panel agent-form" onSubmit={submit}><div className="panel-heading"><div><div className="eyebrow">{editingId ? "EDIT SPECIALIST" : "NEW SPECIALIST"}</div><h2>{editingId ? "Update agent" : "Define an agent"}</h2></div><button type="button" className="icon-button" onClick={closeForm} aria-label="Close agent form"><X size={17} /></button></div><div className="form-grid"><div><label className="field-label">Agent name</label><input required value={name} onChange={event => setName(event.target.value)} /></div><div><label className="field-label">Specialist role</label><input required value={role} onChange={event => setRole(event.target.value)} /></div><div><label className="field-label">Provider</label><select required value={providerType} onChange={event => setProviderType(event.target.value)}>{providers.map(provider => <option key={provider.id} value={provider.provider_type}>{provider.name} ({provider.provider_type})</option>)}</select><small>Choose the service that hosts the model.</small></div><div><label className="field-label">Model ID</label><input required value={modelId} onChange={event => setModelId(event.target.value)} placeholder="openai/gpt-oss-120b" /><small>Enter the provider's model ID only, exactly as documented.</small></div><div className="span-two model-preview"><span>Final model identifier</span><code>{providerType || "provider"}/{modelId.trim() || "model-name"}</code><small>Provider prefix is added automatically.</small></div><div className="span-two"><label className="field-label">Short description</label><input value={description} onChange={event => setDescription(event.target.value)} /></div><div className="span-two"><label className="field-label">System instructions</label><textarea required rows={4} value={systemPrompt} onChange={event => setSystemPrompt(event.target.value)} /></div></div>{error && <div className="inline-error">{error}</div>}<div className="form-footer"><span>Specialist instructions shape every task this agent receives.</span><button className="button button-primary button-small" disabled={creating}>{creating ? <LoaderCircle className="spin" size={14} /> : <Check size={14} />} {editingId ? "Save changes" : "Create agent"}</button></div></form>}
    {!editingId && (agents.length ? <div className="agent-grid">{agents.map(agent => <AgentCard key={agent.id} agent={agent} providerName={providers.find(provider => provider.provider_type === agent.model.split("/", 1)[0])?.name} onToggle={onToggle} onDelete={onDelete} onEdit={beginEdit} />)}</div> : <Empty icon={<Bot size={24} />} title="Your agent network starts here" detail="Create a specialist such as a researcher, architect, critic, or coordinator. Assign different providers and models to each one." action={<button className="button button-primary button-small" onClick={startNew}><Plus size={14} /> Create first agent</button>} />)}
  </>;
}

function WorkspacePage({ agents, providers, onRun }: {
  agents: Agent[]; providers: Provider[]; onRun: (body: { prompt: string; strategy: string; agent_ids: string[]; max_tokens: number }) => Promise<void>;
}) {
  const [prompt, setPrompt] = useState("");
  const [strategy, setStrategy] = useState("parallel");
  const configuredPrefixes = useMemo(() => new Set(providers.map(provider => provider.provider_type)), [providers]);
  const readyAgents = useMemo(
    () => agents.filter(agent => configuredPrefixes.has(agent.model.split("/", 1)[0])),
    [agents, configuredPrefixes]
  );
  const [selected, setSelected] = useState<string[]>([]);
  const [maxTokens, setMaxTokens] = useState(1200);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { setSelected(readyAgents.map(agent => agent.id)); }, [readyAgents]);
  const toggle = (id: string) => {
    if (!readyAgents.some(agent => agent.id === id)) return;
    setSelected(current => current.includes(id) ? current.filter(item => item !== id) : [...current, id]);
  };
  const moveSelected = (id: string, direction: -1 | 1) => setSelected(current => {
    const index = current.indexOf(id);
    const nextIndex = index + direction;
    if (index < 0 || nextIndex < 0 || nextIndex >= current.length) return current;
    const reordered = [...current];
    [reordered[index], reordered[nextIndex]] = [reordered[nextIndex], reordered[index]];
    return reordered;
  });
  const submit = async (event: FormEvent) => {
    event.preventDefault(); setError("");
    if (!selected.length) { setError("Select at least one agent."); return; }
    if (!prompt.trim()) { setError("Write a task before running the network."); return; }
    setRunning(true);
    try { await onRun({ prompt: prompt.trim(), strategy, agent_ids: selected, max_tokens: maxTokens }); }
    catch (issue) { setError(issue instanceof Error ? issue.message : "The run could not be started."); }
    finally { setRunning(false); }
  };
  return <>
    <PageTitle eyebrow="ORCHESTRATION STUDIO" title="Workspace" description="Give your agents a task and choose how they should collaborate." />
    {!providers.length && <div className="alert alert-warning"><CircleHelp size={17} />No provider is configured yet. Connect one in the Providers section before starting a run.</div>}
    {providers.length > 0 && readyAgents.length < agents.length && <div className="alert alert-warning"><CircleHelp size={17} />Some agents are unavailable because their provider is disabled or has no saved API key. Configure the provider before selecting those agents.</div>}
    {!agents.length ? <Empty icon={<Bot size={24} />} title="No active agents" detail="Create at least one agent and assign it a model before orchestrating a task." /> : <form className="workspace-layout" onSubmit={submit}>
      <section className="panel task-panel"><div className="panel-heading"><div><div className="eyebrow">01 / DEFINE THE TASK</div><h2>What should the network solve?</h2></div><Sparkles size={20} /></div><textarea className="task-input" rows={8} value={prompt} onChange={event => setPrompt(event.target.value)} placeholder="Describe the problem, desired outcome, constraints, and any relevant context…" /><div className="task-bottom"><span>{prompt.length.toLocaleString()} / 20,000 characters</span><label>Max output tokens <select value={maxTokens} onChange={event => setMaxTokens(Number(event.target.value))}><option value={512}>512</option><option value={1200}>1,200</option><option value={2048}>2,048</option><option value={4096}>4,096</option></select></label></div>
        <div className="strategy-heading"><div><div className="eyebrow">02 / COLLABORATION</div><h2>Choose a strategy</h2></div></div>
        <div className="strategy-grid">
          <button type="button" className={"strategy-card " + (strategy === "parallel" ? "strategy-selected" : "")} onClick={() => setStrategy("parallel")}><div className="strategy-icon"><Network size={18} /></div><strong>Parallel</strong><span>Agents work independently at the same time. Compare their contributions.</span></button>
          <button type="button" className={"strategy-card " + (strategy === "sequential" ? "strategy-selected" : "")} onClick={() => setStrategy("sequential")}><div className="strategy-icon"><Workflow size={18} /></div><strong>Sequential</strong><span>Each agent receives the earlier agents' outputs as context.</span></button>
          <button type="button" className={"strategy-card " + (strategy === "consensus" ? "strategy-selected" : "")} onClick={() => setStrategy("consensus")}><div className="strategy-icon"><GitBranch size={18} /></div><strong>Consensus</strong><span>Independent answers followed by a synthesis pass from the first agent.</span></button>
        </div>
      </section>
      <aside className="panel team-panel"><div className="panel-heading"><div><div className="eyebrow">03 / ASSEMBLE THE TEAM</div><h2>Choose agents</h2></div><span className="count-bubble">{selected.length}</span></div><p className="panel-description">Select the specialists that should join this run. The order matters for sequential and consensus strategies.</p><div className="team-list">{agents.map(agent => {
          const isReady = readyAgents.some(item => item.id === agent.id);
          const order = selected.indexOf(agent.id);
          return <div className={"team-option " + (selected.includes(agent.id) ? "team-option-selected" : "") + (!isReady ? " team-option-disabled" : "")} key={agent.id}>
            <input type="checkbox" aria-label={"Select " + agent.name} disabled={!isReady} checked={selected.includes(agent.id)} onChange={() => toggle(agent.id)} />
            <span className="team-index">{order >= 0 ? String(order + 1).padStart(2, "0") : "—"}</span>
            <span className="team-details"><strong>{agent.name}</strong><small>Provider: {providers.find(provider => provider.provider_type === agent.model.split("/", 1)[0])?.name ?? agent.model.split("/", 1)[0]} · Model ID: {agent.model.split("/").slice(1).join("/")}</small>{!isReady && <small className="team-provider-warning">Provider not ready</small>}</span>
            <div className="team-order-controls">
              <button type="button" disabled={order <= 0} aria-label={"Move " + agent.name + " up"} onClick={() => moveSelected(agent.id, -1)}><ArrowUp size={13} /></button>
              <button type="button" disabled={order < 0 || order === selected.length - 1} aria-label={"Move " + agent.name + " down"} onClick={() => moveSelected(agent.id, 1)}><ArrowDown size={13} /></button>
            </div>
            <CheckCircle2 size={16} className="team-check" />
          </div>;
        })}</div><div className="run-summary"><div><span>Strategy</span><strong>{strategy}</strong></div><div><span>Team size</span><strong>{selected.length} agents</strong></div></div>{error && <div className="inline-error">{error}</div>}<button type="submit" className="button button-primary run-button" disabled={running || !providers.length || !selected.length}>{running ? <><LoaderCircle className="spin" size={17} /> Agents working…</> : <><Zap size={17} /> Launch agent network <ArrowRight size={16} /></>}</button><small className="privacy-note"><ShieldCheck size={13} /> Requests are sent to the model providers you configured.</small></aside>
    </form>}
  </>;
}

function RunsPage({ runs }: { runs: Run[] }) {
  const [selectedId, setSelectedId] = useState(runs[0]?.id ?? "");
  const current = runs.find(run => run.id === selectedId) ?? runs[0];
  useEffect(() => { if (!runs.some(run => run.id === selectedId)) setSelectedId(runs[0]?.id ?? ""); }, [runs, selectedId]);
  return <>
    <PageTitle eyebrow="EXECUTION LOG" title="Run history" description="Inspect completed tasks, agent contributions, model choices, and execution timings." />
    {!runs.length ? <Empty icon={<Activity size={24} />} title="No execution history" detail="When you launch a task, its result and per-agent trace will be saved here." /> : <div className="runs-layout">
      <section className="panel run-list-panel"><div className="panel-heading"><div><div className="eyebrow">RECENT EXECUTIONS</div><h2>{runs.length} runs</h2></div></div>{runs.map(run => <button className={"run-list-item " + (current?.id === run.id ? "run-list-selected" : "")} key={run.id} onClick={() => setSelectedId(run.id)}><div className="run-list-main"><strong>{run.prompt}</strong><small>{new Date(run.created_at).toLocaleString()}</small></div><div className="run-list-meta"><span className="strategy-tag">{run.strategy}</span><Status good={run.status === "completed"}>{run.status}</Status></div></button>)}</section>
      {current && <section className="panel run-detail"><div className="panel-heading"><div><div className="eyebrow">RUN DETAIL</div><h2>Execution trace</h2></div><Status good={current.status === "completed"}>{current.status}</Status></div><div className="run-prompt"><span>ORIGINAL TASK</span><p>{current.prompt}</p></div><div className="run-detail-meta"><span><Workflow size={14} /> {current.strategy}</span><span><Bot size={14} /> {current.steps.length} agent steps</span><span><Activity size={14} /> {new Date(current.created_at).toLocaleString()}</span></div><div className="trace-heading">AGENT CONTRIBUTIONS</div>{current.steps.map((step, index) => <div className="trace-item" key={step.id}><div className="trace-step-no">{String(index + 1).padStart(2, "0")}</div><div className="trace-content"><div className="trace-title"><strong>{step.agent_name}</strong><span>Provider: {step.model.split("/", 1)[0]} · Model ID: {step.model.split("/").slice(1).join("/")}</span><Status good={step.status === "completed"}>{step.phase}</Status></div>{step.output ? <p>{step.output}</p> : <p className="trace-error">{step.error || "No output"}</p>}<small>{step.duration_ms.toLocaleString()} ms</small></div></div>)}{current.result && <div className="final-result"><div className="eyebrow">FINAL RESULT</div><pre>{current.result}</pre></div>}</section>}
    </div>}
  </>;
}

export default App;
