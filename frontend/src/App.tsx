import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
  type DragEvent,
  type PointerEvent as ReactPointerEvent
} from 'react'
import {
  Activity,
  ArrowDownRight,
  ArrowRight,
  Bot,
  Boxes,
  Check,
  CheckCircle2,
  ChevronRight,
  CircleHelp,
  GitBranch,
  KeyRound,
  LayoutDashboard,
  LoaderCircle,
  LockKeyhole,
  Network,
  Plus,
  RefreshCw,
  Rocket,
  Server,
  Settings2,
  ShieldCheck,
  Sparkles,
  Trash2,
  Workflow,
  X,
  Zap,
  Eye,
  EyeOff,
  Copy
} from 'lucide-react'
import {
  api,
  getAppKey,
  saveAppKey,
  type Agent,
  type Metrics,
  type Provider,
  type Run,
  type WorkflowConnection,
  type WorkflowDiagramUpdate
} from './api'

type Tab = 'overview' | 'providers' | 'workflow' | 'runs'
type DiagramPosition = { x: number; y: number }
const DIAGRAM_NODE_WIDTH = 360
const DIAGRAM_NODE_ANCHOR_Y = 170
const DIAGRAM_START_X = 110
const DIAGRAM_START_Y = 230
const DIAGRAM_STEP_X = 570
const emptyMetrics: Metrics = {
  providers: 0,
  configured_providers: 0,
  agents: 0,
  runs: 0
}

function Status ({ good, children }: { good: boolean; children: ReactNode }) {
  return (
    <span className={'status ' + (good ? 'status-good' : 'status-muted')}>
      <i />
      {children}
    </span>
  )
}
function PageTitle ({
  eyebrow,
  title,
  description,
  action
}: {
  eyebrow: string
  title: string
  description: string
  action?: ReactNode
}) {
  return (
    <div className='page-title'>
      <div>
        <div className='eyebrow'>{eyebrow}</div>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      {action}
    </div>
  )
}
function Empty ({
  icon,
  title,
  detail,
  action
}: {
  icon: ReactNode
  title: string
  detail: string
  action?: ReactNode
}) {
  return (
    <div className='empty-state'>
      <div className='empty-icon'>{icon}</div>
      <h3>{title}</h3>
      <p>{detail}</p>
      {action}
    </div>
  )
}
function StatCard ({
  label,
  value,
  helper,
  icon
}: {
  label: string
  value: string | number
  helper: string
  icon: ReactNode
}) {
  return (
    <div className='stat-card'>
      <div className='stat-top'>
        <span>{label}</span>
        <span className='stat-icon'>{icon}</span>
      </div>
      <div className='stat-value'>{value}</div>
      <div className='stat-helper'>{helper}</div>
    </div>
  )
}

function ProviderCard ({
  provider,
  onSave,
  onDelete
}: {
  provider: Provider
  onSave: (
    id: string,
    body: { api_base: string | null; api_key?: string; enabled: boolean }
  ) => Promise<void>
  onDelete: (id: string) => Promise<void>
}) {
  const [base, setBase] = useState(provider.api_base ?? '')
  const [secretDraft, setSecretDraft] = useState<string | null>(null)
  const [savedSecret, setSavedSecret] = useState<string | null>(null)
  const [keyVisible, setKeyVisible] = useState(false)
  const [keyBusy, setKeyBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const [enabled, setEnabled] = useState(provider.enabled)
  const [saving, setSaving] = useState(false)
  const [localError, setLocalError] = useState('')
  useEffect(() => {
    setBase(provider.api_base ?? '')
    setSecretDraft(null)
    setSavedSecret(null)
    setKeyVisible(false)
    setCopied(false)
    setEnabled(provider.enabled)
  }, [provider])
  const loadSavedSecret = async () => {
    if (savedSecret !== null) return savedSecret
    const result = await api.providerApiKey(provider.id)
    setSavedSecret(result.api_key)
    return result.api_key
  }
  const revealKey = async () => {
    if (keyVisible) {
      setKeyVisible(false)
      return
    }
    setKeyBusy(true)
    setLocalError('')
    try {
      if (secretDraft === null && provider.has_api_key) await loadSavedSecret()
      setKeyVisible(true)
    } catch (error) {
      setLocalError(
        error instanceof Error ? error.message : 'Could not reveal API key.'
      )
    } finally {
      setKeyBusy(false)
    }
  }
  const copyKey = async () => {
    setKeyBusy(true)
    setLocalError('')
    setCopied(false)
    try {
      let value = secretDraft?.trim() || savedSecret
      if (!value && provider.has_api_key) value = await loadSavedSecret()
      if (!value) throw new Error('Enter or save an API key before copying it.')
      if (!navigator.clipboard?.writeText)
        throw new Error('Clipboard access is unavailable in this browser.')
      setKeyVisible(true)
      await navigator.clipboard.writeText(value)
      setCopied(true)
    } catch (error) {
      setLocalError(
        error instanceof Error ? error.message : 'Could not copy API key.'
      )
    } finally {
      setKeyBusy(false)
    }
  }
  const submit = async () => {
    setSaving(true)
    setLocalError('')
    try {
      const body: {
        api_base: string | null
        api_key?: string
        enabled: boolean
      } = { api_base: base.trim() || null, enabled }
      if (secretDraft?.trim()) body.api_key = secretDraft.trim()
      await onSave(provider.id, body)
      setSecretDraft(null)
      setSavedSecret(null)
      setKeyVisible(false)
      setCopied(false)
    } catch (error) {
      setLocalError(
        error instanceof Error ? error.message : 'Could not save provider.'
      )
    } finally {
      setSaving(false)
    }
  }
  const remove = async () => {
    try {
      await onDelete(provider.id)
    } catch (error) {
      setLocalError(
        error instanceof Error ? error.message : 'Could not remove provider.'
      )
    }
  }
  return (
    <div className='provider-card'>
      <div className='provider-head'>
        <div className='provider-mark'>
          <Server size={19} />
        </div>
        <div className='provider-identity'>
          <strong>{provider.name}</strong>
          <span>Provider prefix: {provider.provider_type}</span>
        </div>
        <Status
          good={
            provider.enabled &&
            (provider.has_api_key || provider.provider_type === 'ollama')
          }
        >
          {provider.has_api_key
            ? 'Key saved'
            : provider.provider_type === 'ollama'
            ? 'Local endpoint'
            : 'Needs setup'}
        </Status>
      </div>
      <label className='field-label'>API base URL</label>
      <input
        value={base}
        onChange={event => setBase(event.target.value)}
        placeholder='https://api.example.com/v1'
      />
      <label className='field-label'>API key</label>
      <div className='provider-api-key-row'>
        <input
          type={keyVisible ? 'text' : 'password'}
          autoComplete='new-password'
          value={secretDraft ?? savedSecret ?? ''}
          onChange={event => {
            setSecretDraft(event.target.value)
            setCopied(false)
          }}
          placeholder={
            provider.has_api_key
              ? 'Saved — reveal or copy, or enter a new key'
              : provider.provider_type === 'ollama'
              ? 'Not required for local Ollama'
              : 'Paste provider API key'
          }
        />
        <div className='provider-api-key-actions'>
          <button
            type='button'
            className='icon-button'
            onClick={() => void revealKey()}
            disabled={keyBusy}
            title={keyVisible ? 'Hide API key' : 'Reveal API key'}
            aria-label={keyVisible ? 'Hide API key' : 'Reveal API key'}
          >
            {keyBusy ? (
              <LoaderCircle className='spin' size={15} />
            ) : keyVisible ? (
              <EyeOff size={15} />
            ) : (
              <Eye size={15} />
            )}
          </button>
          <button
            type='button'
            className='icon-button'
            onClick={() => void copyKey()}
            disabled={keyBusy}
            title={copied ? 'Copied' : 'Copy API key'}
            aria-label='Copy API key'
          >
            {copied ? <Check size={15} /> : <Copy size={15} />}
          </button>
        </div>
      </div>
      <small className='field-help'>
        {provider.has_api_key
          ? 'Reveal the saved key or copy it. Leave unchanged to keep it; enter a new value to replace it.'
          : 'Enter the provider API key here. It is encrypted before being stored.'}
      </small>
      {provider.provider_type === 'meta_llama' && (
        <small className='field-help'>
          Meta's first-party Llama API has been retired. Use an active host such
          as Groq or Together AI for Llama models, or enter your own compatible
          endpoint here.
        </small>
      )}
      <div className='provider-actions'>
        <label className='switch-label'>
          <input
            type='checkbox'
            checked={enabled}
            onChange={event => setEnabled(event.target.checked)}
          />
          <span>Enabled</span>
        </label>
        <div className='button-row'>
          <button
            className='button button-secondary button-small'
            onClick={remove}
            title='Remove provider'
          >
            <Trash2 size={14} />
          </button>
          <button
            className='button button-primary button-small'
            disabled={saving}
            onClick={submit}
          >
            {saving ? (
              <LoaderCircle className='spin' size={14} />
            ) : (
              <Check size={14} />
            )}{' '}
            Save
          </button>
        </div>
      </div>
      {localError && <div className='inline-error'>{localError}</div>}
    </div>
  )
}

function App () {
  const [tab, setTab] = useState<Tab>('overview')
  const [providers, setProviders] = useState<Provider[]>([])
  const [agents, setAgents] = useState<Agent[]>([])
  const [workflowIds, setWorkflowIds] = useState<string[]>(() => {
    try {
      const saved = JSON.parse(
        window.localStorage.getItem('ai-ecosystem-workflow') ?? '[]'
      )
      return Array.isArray(saved)
        ? saved
            .filter((value): value is string => typeof value === 'string')
            .slice(0, 12)
        : []
    } catch {
      return []
    }
  })
  const [runs, setRuns] = useState<Run[]>([])
  const [metrics, setMetrics] = useState<Metrics>(emptyMetrics)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [appKey, setAppKey] = useState(getAppKey())
  const [keyOpen, setKeyOpen] = useState(false)
  const [keyError, setKeyError] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const load = useCallback(async (quiet = false) => {
    if (quiet) setRefreshing(true)
    else setLoading(true)
    setError('')
    try {
      const [providerData, agentData, runData, metricData] = await Promise.all([
        api.providers(),
        api.agents(),
        api.runs(),
        api.metrics()
      ])
      setProviders(providerData)
      setAgents(agentData)
      setRuns(runData)
      setMetrics(metricData)
    } catch (loadError) {
      setError(
        loadError instanceof Error
          ? loadError.message
          : 'Unable to reach the API.'
      )
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])
  const configuredProviders = useMemo(
    () =>
      providers.filter(
        provider =>
          provider.enabled &&
          (provider.has_api_key || provider.provider_type === 'ollama')
      ),
    [providers]
  )

  const saveKey = async (event: FormEvent) => {
    event.preventDefault()
    const previousKey = getAppKey()
    saveAppKey(appKey)
    setKeyError('')
    try {
      // Health is intentionally public; use a protected endpoint to verify the access key.
      await api.metrics()
      await load(true)
      setKeyOpen(false)
      setNotice('Application key saved for this browser session.')
    } catch (issue) {
      saveAppKey(previousKey)
      setAppKey(previousKey)
      setKeyError(issue instanceof Error ? issue.message : 'Key check failed.')
    }
  }
  const flash = (message: string) => {
    setNotice(message)
    window.setTimeout(() => setNotice(''), 3200)
  }
  const saveProvider = async (
    id: string,
    body: { api_base: string | null; api_key?: string; enabled: boolean }
  ) => {
    await api.updateProvider(id, body)
    await load(true)
    flash('Provider settings saved.')
  }
  const saveProviderKey = async (id: string, api_key: string) => {
    await api.updateProvider(id, { api_key })
    await load(true)
    flash('API key saved.')
  }
  const deleteProvider = async (id: string) => {
    if (
      !window.confirm(
        'Remove this provider configuration? Agents using it will no longer be able to run.'
      )
    )
      return
    await api.deleteProvider(id)
    await load(true)
    flash('Provider removed.')
  }
  const saveAgent = async (agent: Agent) => {
    await api.updateAgent(agent.id, { enabled: !agent.enabled })
    await load(true)
  }
  const removeAgent = async (id: string): Promise<boolean> => {
    if (!window.confirm('Delete this agent? Existing run history will remain.'))
      return false
    await api.deleteAgent(id)
    await load(true)
    flash('Agent deleted.')
    return true
  }
  const nav = [
    { id: 'overview' as const, label: 'Overview', icon: LayoutDashboard },
    {
      id: 'providers' as const,
      label: 'Providers',
      icon: Boxes,
      count: providers.length
    },
    {
      id: 'workflow' as const,
      label: 'Agent workflow',
      icon: Workflow,
      count: agents.length
    },
    { id: 'runs' as const, label: 'Run history', icon: Activity }
  ]

  return (
    <div className='app-shell'>
      <aside className='sidebar'>
        <div className='brand'>
          <div className='brand-symbol'>
            <Network size={21} />
          </div>
          <div>
            <strong>AI Ecosystem</strong>
            <span>CONNECTED INTELLIGENCE</span>
          </div>
        </div>
        <div className='workspace-label'>WORKSPACE</div>
        <nav>
          {nav.map(item => {
            const Icon = item.icon
            return (
              <button
                key={item.id}
                className={'nav-item ' + (tab === item.id ? 'nav-active' : '')}
                onClick={() => setTab(item.id)}
              >
                <Icon size={17} />
                <span>{item.label}</span>
                {item.count !== undefined && <small>{item.count}</small>}
              </button>
            )
          })}
        </nav>
        <div className='sidebar-bottom'>
          <div className='connection-card'>
            <div className='connection-title'>
              <span className='pulse-dot' /> PLATFORM STATUS
            </div>
            <strong>{error ? 'Connection issue' : 'Workspace ready'}</strong>
            <p>
              {error
                ? 'API unavailable or access denied.'
                : configuredProviders.length +
                  ' provider connections configured'}
            </p>
          </div>
          <button className='nav-item' onClick={() => setKeyOpen(!keyOpen)}>
            <Settings2 size={17} />
            <span>Access settings</span>
          </button>
          <div className='sidebar-version'>
            <span>AI ECOSYSTEM</span>
            <span>v0.2.0 · SELF-HOSTED</span>
          </div>
        </div>
      </aside>

      <main className='main-shell'>
        <header className='topbar'>
          <div className='crumb'>
            <span>Workspace</span>
            <ChevronRight size={14} />
            <strong>{nav.find(item => item.id === tab)?.label}</strong>
          </div>
          <div className='top-actions'>
            <div
              className={
                'live-indicator ' +
                (loading || refreshing
                  ? 'checking'
                  : error
                  ? 'offline'
                  : 'online')
              }
              role='status'
              aria-live='polite'
            >
              <span />
              {loading
                ? 'Checking API'
                : error
                ? 'API offline'
                : refreshing
                ? 'Refreshing API'
                : 'API connected'}
            </div>
            <button
              className='button button-quiet button-small'
              onClick={() => void load(true)}
              disabled={refreshing}
            >
              {refreshing ? (
                <LoaderCircle className='spin' size={15} />
              ) : (
                <RefreshCw size={15} />
              )}{' '}
              Refresh
            </button>
            <button
              className='icon-button top-key'
              onClick={() => setKeyOpen(!keyOpen)}
              aria-label='Access settings'
            >
              <KeyRound size={17} />
            </button>
          </div>
        </header>

        {keyOpen && (
          <form className='key-panel' onSubmit={saveKey}>
            <div>
              <LockKeyhole size={18} />
              <div>
                <strong>Application access key</strong>
                <p>
                  Only needed when APP_API_KEY is configured on the server. Kept
                  in this browser tab's session storage.
                </p>
              </div>
            </div>
            <input
              type='password'
              value={appKey}
              onChange={event => setAppKey(event.target.value)}
              placeholder='Enter application API key'
            />
            <button
              className='button button-primary button-small'
              type='submit'
            >
              Save key
            </button>
            {keyError && <span className='inline-error'>{keyError}</span>}
          </form>
        )}

        {error && (
          <div className='alert alert-error'>
            <CircleHelp size={17} />
            <span>{error}</span>
            <button onClick={() => void load()}>
              <RefreshCw size={14} /> Retry
            </button>
          </div>
        )}
        {notice && (
          <div className='toast'>
            <CheckCircle2 size={16} />
            {notice}
          </div>
        )}

        <div
          className={
            'page-content ' +
            (tab === 'workflow' ? 'page-content-workflow' : '')
          }
        >
          {loading ? (
            <div className='loading-state'>
              <LoaderCircle className='spin' size={25} />
              <span>Connecting to your AI workspace…</span>
            </div>
          ) : (
            <>
              {tab === 'overview' && (
                <Overview
                  metrics={metrics}
                  providers={providers}
                  agents={agents}
                  runs={runs}
                  onNavigate={setTab}
                />
              )}
              {tab === 'providers' && (
                <ProvidersPage
                  providers={providers}
                  onSave={saveProvider}
                  onDelete={deleteProvider}
                  onCreated={async () => {
                    await load(true)
                    flash('Provider added.')
                  }}
                />
              )}
              {tab === 'workflow' && (
                <WorkflowPage
                  agents={agents}
                  providers={providers}
                  workflowIds={workflowIds}
                  setWorkflowIds={setWorkflowIds}
                  onSaveKey={saveProviderKey}
                  onChanged={async () => {
                    await load(true)
                    flash('Agent saved.')
                  }}
                  onToggle={saveAgent}
                  onDelete={removeAgent}
                  onRun={async body => {
                    const created = await api.run(body)
                    await load(true)
                    setTab('runs')
                    flash('Workflow ' + created.status + '.')
                  }}
                />
              )}
              {tab === 'runs' && <RunsPage runs={runs} />}
            </>
          )}
        </div>
        <footer className='footer'>
          <span>AI Ecosystem · Multi-agent orchestration</span>
          <span>
            <ShieldCheck size={13} /> Provider credentials stay server-side
          </span>
        </footer>
      </main>
    </div>
  )
}

function Overview ({
  metrics,
  providers,
  agents,
  runs,
  onNavigate
}: {
  metrics: Metrics
  providers: Provider[]
  agents: Agent[]
  runs: Run[]
  onNavigate: (tab: Tab) => void
}) {
  const ready = providers.filter(
    provider =>
      provider.enabled &&
      (provider.has_api_key || provider.provider_type === 'ollama')
  )
  return (
    <>
      <PageTitle
        eyebrow='SYSTEM OVERVIEW'
        title='Your AI network'
        description='A connected workspace for models, agents, and collaborative execution.'
        action={
          <button
            className='button button-primary'
            onClick={() => onNavigate('workflow')}
          >
            <Sparkles size={16} /> New run <ArrowRight size={15} />
          </button>
        }
      />
      <div className='stat-grid'>
        <StatCard
          label='Provider connections'
          value={ready.length + ' / ' + metrics.providers}
          helper='Configured and enabled'
          icon={<Boxes size={18} />}
        />
        <StatCard
          label='Active agents'
          value={agents.filter(agent => agent.enabled).length}
          helper={agents.length + ' defined in your workspace'}
          icon={<Bot size={18} />}
        />
        <StatCard
          label='Total executions'
          value={metrics.runs}
          helper='Persisted multi-agent runs'
          icon={<Activity size={18} />}
        />
        <StatCard
          label='Agent capacity'
          value={
            agents.filter(agent => agent.enabled).length ? 'Ready' : 'Set up'
          }
          helper='Up to 12 agents per run'
          icon={<Zap size={18} />}
        />
      </div>
      <div className='overview-grid'>
        <section className='panel network-panel'>
          <div className='panel-heading'>
            <div>
              <div className='eyebrow'>LIVE TOPOLOGY</div>
              <h2>Connected ecosystem</h2>
            </div>
            <Status good={ready.length > 0}>{ready.length} ready</Status>
          </div>
          <div className='topology'>
            <div className='topology-core'>
              <div className='core-orbit'>
                <Network size={27} />
              </div>
              <strong>ORCHESTRATOR</strong>
              <span>Task coordination</span>
            </div>
            <div className='topology-lines'>
              <div />
              <div />
              <div />
              <div />
            </div>
            <div className='topology-nodes'>
              {(ready.length ? ready.slice(0, 4) : providers.slice(0, 4)).map(
                provider => (
                  <div className='topology-node' key={provider.id}>
                    <span className='node-dot' />
                    <strong>{provider.name}</strong>
                    <small>{provider.provider_type}</small>
                  </div>
                )
              )}
            </div>
            <div className='topology-caption'>
              <GitBranch size={14} /> Provider adapters · Model routing · Shared
              execution traces
            </div>
          </div>
          <div className='panel-bottom-link'>
            <span>Agent network</span>
            <strong>
              {agents.filter(agent => agent.enabled).length} active specialists
            </strong>
            <button
              className='text-button'
              onClick={() => onNavigate('workflow')}
            >
              Manage agents <ArrowRight size={14} />
            </button>
          </div>
        </section>
        <section className='panel activity-panel'>
          <div className='panel-heading'>
            <div>
              <div className='eyebrow'>RECENT ACTIVITY</div>
              <h2>Latest runs</h2>
            </div>
            <button className='text-button' onClick={() => onNavigate('runs')}>
              View all <ArrowRight size={14} />
            </button>
          </div>
          {runs.length ? (
            <div className='activity-list'>
              {runs.slice(0, 5).map(run => (
                <div className='activity-item' key={run.id}>
                  <div
                    className={
                      'activity-icon ' +
                      (run.status === 'completed' ? 'success' : 'muted')
                    }
                  >
                    <Activity size={16} />
                  </div>
                  <div className='activity-copy'>
                    <strong>{run.prompt}</strong>
                    <span>
                      {run.strategy === 'workflow'
                        ? 'Arrow workflow'
                        : run.strategy}{' '}
                      · {run.steps.length} agent steps
                    </span>
                  </div>
                  <Status good={run.status === 'completed'}>
                    {run.status}
                  </Status>
                </div>
              ))}
            </div>
          ) : (
            <Empty
              icon={<Activity size={22} />}
              title='No runs yet'
              detail='Your first multi-agent task will appear here.'
              action={
                <button
                  className='text-button'
                  onClick={() => onNavigate('workflow')}
                >
                  Start a run <ArrowRight size={14} />
                </button>
              }
            />
          )}
        </section>
      </div>
      <section className='setup-strip'>
        <div className='setup-icon'>
          <Rocket size={20} />
        </div>
        <div>
          <strong>Build your first agent workflow</strong>
          <p>
            Connect a provider, create specialist agents, then let them
            collaborate on a task.
          </p>
        </div>
        <div className='setup-actions'>
          <button
            className='button button-secondary button-small'
            onClick={() => onNavigate('providers')}
          >
            Connect provider <ArrowDownRight size={14} />
          </button>
          <button
            className='button button-primary button-small'
            onClick={() => onNavigate('workflow')}
          >
            Create agent <Plus size={14} />
          </button>
        </div>
      </section>
    </>
  )
}

function ProvidersPage ({
  providers,
  onSave,
  onDelete,
  onCreated
}: {
  providers: Provider[]
  onSave: (
    id: string,
    body: { api_base: string | null; api_key?: string; enabled: boolean }
  ) => Promise<void>
  onDelete: (id: string) => Promise<void>
  onCreated: () => Promise<void>
}) {
  const [name, setName] = useState('')
  const [secret, setSecret] = useState('')
  const [base, setBase] = useState('')
  const [adding, setAdding] = useState(false)
  const [error, setError] = useState('')
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setAdding(true)
    setError('')
    try {
      await api.createProvider({
        name,
        api_key: secret.trim() || undefined,
        api_base: base || null
      })
      setName('')
      setSecret('')
      setBase('')
      await onCreated()
    } catch (issue) {
      setError(
        issue instanceof Error ? issue.message : 'Could not add provider.'
      )
    } finally {
      setAdding(false)
    }
  }
  return (
    <>
      <PageTitle
        eyebrow='MODEL CONNECTIVITY'
        title='Providers'
        description='Configure the services that host models. Select one provider separately from its upstream model ID when creating an agent box.'
      />
      <div className='section-intro'>
        <div>
          <strong>{providers.length} provider adapters</strong>
          <span>
            Choose a provider in the Agent workflow builder; provider prefixes
            are added automatically.
          </span>
        </div>
        <div className='legend'>
          <Status good>Configured</Status>
          <Status good={false}>Needs setup</Status>
        </div>
      </div>
      {providers.length ? (
        <div className='provider-grid'>
          {providers.map(provider => (
            <ProviderCard
              key={provider.id}
              provider={provider}
              onSave={onSave}
              onDelete={onDelete}
            />
          ))}
        </div>
      ) : (
        <Empty
          icon={<Boxes size={24} />}
          title='No providers yet'
          detail='Add a provider endpoint to give agents access to a model.'
        />
      )}
      <form className='panel add-provider' onSubmit={submit}>
        <div className='panel-heading'>
          <div>
            <div className='eyebrow'>EXTEND THE NETWORK</div>
            <h2>Add provider</h2>
          </div>
          <Plus size={19} />
        </div>
        <p className='panel-description'>
          Connect a provider by entering its display name, API key, and optional
          API base URL. The provider prefix is generated from the display name.
          You can manage saved credentials in API keys.
        </p>
        <div className='form-grid three'>
          <div>
            <label className='field-label'>Display name</label>
            <input
              required
              minLength={2}
              value={name}
              onChange={event => setName(event.target.value)}
              placeholder='Groq'
            />
          </div>
          <div>
            <label className='field-label'>API key</label>
            <input
              type='password'
              autoComplete='new-password'
              value={secret}
              onChange={event => setSecret(event.target.value)}
              placeholder='Paste provider API key'
            />
          </div>
          <div>
            <label className='field-label'>API base URL</label>
            <input
              value={base}
              onChange={event => setBase(event.target.value)}
              placeholder='https://host/v1'
            />
          </div>
        </div>
        {error && <div className='inline-error'>{error}</div>}
        <div className='form-footer'>
          <span>
            The technical provider prefix is generated automatically from the
            display name.
          </span>
          <button
            className='button button-primary button-small'
            disabled={adding}
          >
            {adding ? (
              <LoaderCircle className='spin' size={14} />
            ) : (
              <Plus size={14} />
            )}{' '}
            Add provider
          </button>
        </div>
      </form>
    </>
  )
}

function WorkflowPage ({
  agents,
  providers,
  workflowIds,
  setWorkflowIds,
  onSaveKey,
  onChanged,
  onToggle,
  onDelete,
  onRun
}: {
  agents: Agent[]
  providers: Provider[]
  workflowIds: string[]
  setWorkflowIds: (update: string[] | ((current: string[]) => string[])) => void
  onSaveKey: (providerId: string, key: string) => Promise<void>
  onChanged: () => Promise<void>
  onToggle: (agent: Agent) => void
  onDelete: (id: string) => Promise<boolean>
  onRun: (body: {
    agent_ids: string[]
    connections: WorkflowConnection[]
    max_tokens: number
  }) => Promise<void>
}) {
  const [formOpen, setFormOpen] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [nodeType, setNodeType] = useState<'question' | 'specialist'>(
    'question'
  )
  const [name, setName] = useState('')
  const [role, setRole] = useState('')
  const [description, setDescription] = useState('')
  const [providerType, setProviderType] = useState(
    providers[0]?.provider_type ?? ''
  )
  const [modelId, setModelId] = useState('')
  const [userQuestion, setUserQuestion] = useState('')
  const [systemPrompt, setSystemPrompt] = useState('')
  const [webResearchEnabled, setWebResearchEnabled] = useState(true)
  const [maxResearchSearches, setMaxResearchSearches] = useState(2)
  const [researchInstructions, setResearchInstructions] = useState('')
  const [maxTokens, setMaxTokens] = useState(1200)
  const [creating, setCreating] = useState(false)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')
  const [canvasError, setCanvasError] = useState('')
  const [keyDialogProvider, setKeyDialogProvider] = useState<Provider | null>(
    null
  )
  const [providerKey, setProviderKey] = useState('')
  const [savingProviderKey, setSavingProviderKey] = useState(false)
  const [providerKeyError, setProviderKeyError] = useState('')
  const [diagramLoaded, setDiagramLoaded] = useState(false)
  const [diagramSyncState, setDiagramSyncState] = useState<
    'loading' | 'saved' | 'saving' | 'error'
  >('loading')
  const diagramSaveQueue = useRef<Promise<void>>(Promise.resolve())
  const diagramSaveVersion = useRef(0)
  const diagramHydrated = useRef(false)
  const latestDiagramPayload = useRef<WorkflowDiagramUpdate>({
    node_ids: workflowIds,
    positions: {},
    scales: {},
    connections: []
  })
  const [nodeScales, setNodeScales] = useState<Record<string, number>>(() => {
    try {
      const stored = JSON.parse(
        window.localStorage.getItem('ai-ecosystem-workflow-scales') ?? '{}'
      )
      if (!stored || typeof stored !== 'object' || Array.isArray(stored))
        return {}
      return Object.fromEntries(
        Object.entries(stored).filter(
          (entry): entry is [string, number] =>
            typeof entry[1] === 'number' &&
            Number.isFinite(entry[1]) &&
            entry[1] >= 0.7 &&
            entry[1] <= 1.5
        )
      )
    } catch {
      return {}
    }
  })
  const [nodePositions, setNodePositions] = useState<
    Record<string, DiagramPosition>
  >(() => {
    try {
      const stored = JSON.parse(
        window.localStorage.getItem('ai-ecosystem-workflow-positions') ?? '{}'
      )
      if (!stored || typeof stored !== 'object' || Array.isArray(stored))
        return {}
      return Object.fromEntries(
        Object.entries(stored).filter(
          (entry): entry is [string, DiagramPosition] => {
            const value = entry[1] as Partial<DiagramPosition> | undefined
            return (
              !!value && Number.isFinite(value.x) && Number.isFinite(value.y)
            )
          }
        )
      )
    } catch {
      return {}
    }
  })
  const [workflowConnections, setWorkflowConnections] = useState<
    WorkflowConnection[]
  >(() => {
    try {
      const saved = window.localStorage.getItem(
        'ai-ecosystem-workflow-connections'
      )
      if (saved !== null) {
        const parsed = JSON.parse(saved)
        if (Array.isArray(parsed))
          return parsed.filter(
            (item): item is WorkflowConnection =>
              !!item &&
              typeof item.source_id === 'string' &&
              typeof item.target_id === 'string'
          )
      }
      const legacyIds = JSON.parse(
        window.localStorage.getItem('ai-ecosystem-workflow') ?? '[]'
      )
      if (!Array.isArray(legacyIds)) return []
      const oldOrder = legacyIds
        .filter((id): id is string => typeof id === 'string')
        .slice(0, 12)
      return oldOrder.slice(1).map((target_id, index) => ({
        source_id: oldOrder[index],
        target_id
      }))
    } catch {
      return []
    }
  })
  const [connectionDraft, setConnectionDraft] = useState<{
    sourceId: string
    x: number
    y: number
  } | null>(null)
  const boardRef = useRef<HTMLDivElement | null>(null)
  const activeNodeDrag = useRef<{
    agentId: string
    pointerId: number
    offsetX: number
    offsetY: number
  } | null>(null)
  const activeNodeResize = useRef<{
    agentId: string
    pointerId: number
    startX: number
    startY: number
    startScale: number
  } | null>(null)
  const activeConnection = useRef<{
    sourceId: string
    pointerId: number
  } | null>(null)

  const agentById = useMemo(
    () =>
      new Map<string, Agent>(agents.map(agent => [agent.id, agent] as const)),
    [agents]
  )
  const providerFor = (agent: Agent) =>
    providers.find(
      provider => provider.provider_type === agent.model.split('/', 1)[0]
    )
  const isReady = (agent: Agent) => {
    const provider = providerFor(agent)
    return (
      agent.enabled &&
      !!provider &&
      provider.enabled &&
      (provider.has_api_key || provider.provider_type === 'ollama')
    )
  }
  const workflowAgents = workflowIds
    .map(id => agentById.get(id))
    .filter((agent): agent is Agent => !!agent)
  latestDiagramPayload.current = {
    node_ids: workflowIds,
    positions: nodePositions,
    scales: nodeScales,
    connections: workflowConnections
  }
  const positionFor = (agentId: string, index: number): DiagramPosition =>
    nodePositions[agentId] ?? {
      x: DIAGRAM_START_X + index * DIAGRAM_STEP_X,
      y: DIAGRAM_START_Y
    }
  const scaleFor = (agentId: string): number => nodeScales[agentId] ?? 1
  const diagramPositions = workflowAgents.map((agent, index) => ({
    position: positionFor(agent.id, index),
    scale: scaleFor(agent.id)
  }))
  const maxDiagramX = diagramPositions.reduce(
    (value, item) =>
      Math.max(value, item.position.x + DIAGRAM_NODE_WIDTH * item.scale + 180),
    0
  )
  const maxDiagramY = diagramPositions.reduce(
    (value, item) => Math.max(value, item.position.y + 540 * item.scale),
    0
  )
  const diagramSize = {
    width: workflowAgents.length ? Math.max(1500, maxDiagramX + 80) : '100%',
    height: Math.max(820, maxDiagramY + 80)
  }
  const rootNodes = workflowAgents.filter(
    agent => agent.node_type === 'question'
  )
  const rootNode = rootNodes.length === 1 ? rootNodes[0] : undefined
  const hasValidRoot = !!rootNode && !!rootNode.user_question?.trim()
  const graphError = (() => {
    if (!workflowAgents.length)
      return 'Add a question / start box, then connect specialist boxes with arrows.'
    if (!rootNode || rootNodes.length !== 1)
      return 'Add exactly one question / start box to the diagram.'
    if (!rootNode.user_question?.trim())
      return 'The question / start box needs a user question.'
    const selected = new Set(workflowAgents.map(agent => agent.id))
    const outgoing = new Map<string, string[]>(
      workflowAgents.map(agent => [agent.id, []] as const)
    )
    const indegree = new Map<string, number>(
      workflowAgents.map(agent => [agent.id, 0] as const)
    )
    const uniqueEdges = new Set<string>()
    for (const edge of workflowConnections) {
      if (!selected.has(edge.source_id) || !selected.has(edge.target_id))
        return 'An arrow points to a box that is no longer on the diagram.'
      if (edge.source_id === edge.target_id)
        return 'A box cannot connect to itself.'
      if (agentById.get(edge.target_id)?.node_type === 'question')
        return 'The question / start box cannot receive an incoming arrow.'
      const key = edge.source_id + '→' + edge.target_id
      if (uniqueEdges.has(key)) return 'Duplicate arrows are not allowed.'
      uniqueEdges.add(key)
      outgoing.get(edge.source_id)?.push(edge.target_id)
      indegree.set(edge.target_id, (indegree.get(edge.target_id) ?? 0) + 1)
    }
    const queue = workflowAgents
      .filter(agent => indegree.get(agent.id) === 0)
      .map(agent => agent.id)
    let visitedCount = 0
    while (queue.length) {
      const current = queue.shift()!
      visitedCount += 1
      for (const target of outgoing.get(current) ?? []) {
        const next = (indegree.get(target) ?? 0) - 1
        indegree.set(target, next)
        if (next === 0) queue.push(target)
      }
    }
    if (visitedCount !== workflowAgents.length)
      return 'Arrows cannot form a loop. Remove an arrow to break the cycle.'
    const reached = new Set<string>([rootNode.id])
    const pending = [rootNode.id]
    while (pending.length) {
      const current = pending.pop()!
      for (const target of outgoing.get(current) ?? []) {
        if (!reached.has(target)) {
          reached.add(target)
          pending.push(target)
        }
      }
    }
    if (reached.size !== workflowAgents.length)
      return 'Connect every specialist to the question / start box. One source can connect to multiple specialists.'
    return ''
  })()
  const workflowReady =
    diagramLoaded &&
    diagramSyncState === 'saved' &&
    hasValidRoot &&
    !graphError &&
    workflowAgents.every(isReady)

  useEffect(() => {
    const selectedIds = new Set(workflowIds.filter(id => agentById.has(id)))
    setWorkflowIds(current => {
      const next = current.filter(id => agentById.has(id))
      return next.length === current.length ? current : next
    })
    setNodePositions(current =>
      Object.fromEntries(
        Object.entries(current).filter(([id]) => selectedIds.has(id))
      )
    )
    setNodeScales(current =>
      Object.fromEntries(
        Object.entries(current).filter(([id]) => selectedIds.has(id))
      )
    )
    setWorkflowConnections(current =>
      current.filter(
        edge =>
          selectedIds.has(edge.source_id) && selectedIds.has(edge.target_id)
      )
    )
  }, [agentById, workflowIds])

  // Load the shared diagram from the database. Existing browser-saved diagrams
  // are migrated once if the database has never stored a diagram.
  useEffect(() => {
    let cancelled = false
    const clearLegacyBrowserCopies = () => {
      for (const key of [
        'ai-ecosystem-workflow',
        'ai-ecosystem-workflow-positions',
        'ai-ecosystem-workflow-scales',
        'ai-ecosystem-workflow-connections'
      ]) {
        try {
          window.localStorage.removeItem(key)
        } catch {
          /* Storage may be unavailable. */
        }
      }
    }
    const applyDiagram = (diagram: {
      node_ids: string[]
      positions: Record<string, DiagramPosition>
      scales: Record<string, number>
      connections: WorkflowConnection[]
    }) => {
      setWorkflowIds(diagram.node_ids)
      setNodePositions(diagram.positions)
      setNodeScales(diagram.scales)
      setWorkflowConnections(diagram.connections)
    }

    const loadSavedDiagram = async () => {
      try {
        const saved = await api.workflowDiagram()
        if (cancelled) return

        if (saved.updated_at) {
          const validIds = saved.node_ids.filter(id => agentById.has(id))
          const validQuestionIds = validIds.filter(
            id => agentById.get(id)?.node_type === 'question'
          )
          const retainedIds =
            validQuestionIds.length > 1
              ? validIds
                  .filter(id => agentById.get(id)?.node_type !== 'question')
                  .concat(validQuestionIds.slice(0, 1))
              : validIds
          const retainedSet = new Set(retainedIds)
          const validIds = saved.node_ids.filter(id => agentById.has(id))
          const validQuestionIds = validIds.filter(
            id => agentById.get(id)?.node_type === 'question'
          )
          const retainedIds =
            validQuestionIds.length > 1
              ? validIds
                  .filter(id => agentById.get(id)?.node_type !== 'question')
                  .concat(validQuestionIds.slice(0, 1))
              : validIds
          const retainedSet = new Set(retainedIds)
          applyDiagram({
            node_ids: retainedIds,
            positions: Object.fromEntries(
              Object.entries(saved.positions).filter(([id]) =>
                retainedSet.has(id)
              )
            ),
            scales: Object.fromEntries(
              Object.entries(saved.scales).filter(([id]) => retainedSet.has(id))
            ),
            connections: saved.connections.filter(
              edge =>
                retainedSet.has(edge.source_id) &&
                retainedSet.has(edge.target_id) &&
                agentById.get(edge.target_id)?.node_type !== 'question'
            )
          })
        } else {
          const legacyIds = workflowIds
            .filter(id => agentById.has(id))
            .slice(0, 12)
          const questionIds = legacyIds.filter(
            id => agentById.get(id)?.node_type === 'question'
          )
          const retainedIds =
            questionIds.length > 1
              ? legacyIds
                  .filter(id => agentById.get(id)?.node_type !== 'question')
                  .concat(questionIds.slice(0, 1))
              : legacyIds
          const retainedSet = new Set(retainedIds)
          const legacyDiagram: WorkflowDiagramUpdate = {
            node_ids: retainedIds,
            positions: Object.fromEntries(
              Object.entries(nodePositions).filter(([id]) =>
                retainedSet.has(id)
              )
            ),
            scales: Object.fromEntries(
              Object.entries(nodeScales).filter(([id]) => retainedSet.has(id))
            ),
            connections: workflowConnections.filter(
              edge =>
                retainedSet.has(edge.source_id) &&
                retainedSet.has(edge.target_id) &&
                agentById.get(edge.target_id)?.node_type !== 'question'
            )
          }
          if (
            legacyDiagram.node_ids.length ||
            Object.keys(legacyDiagram.positions).length ||
            Object.keys(legacyDiagram.scales).length ||
            legacyDiagram.connections.length
          ) {
            const migrated = await api.saveWorkflowDiagram(legacyDiagram)
            if (cancelled) return
            applyDiagram(migrated)
          } else {
            applyDiagram({
              node_ids: [],
              positions: {},
              scales: {},
              connections: []
            })
          }
        }
        clearLegacyBrowserCopies()
        diagramHydrated.current = true
        setDiagramLoaded(true)
        setDiagramSyncState('saved')
      } catch (issue) {
        if (cancelled) return
        setDiagramSyncState('error')
        setCanvasError(
          issue instanceof Error
            ? 'Could not load the database-saved diagram: ' + issue.message
            : 'Could not load the database-saved diagram.'
        )
      }
    }
    void loadSavedDiagram()
    return () => {
      cancelled = true
    }
  }, [])

  // Save the latest snapshot when the browser refreshes or closes the page.
  useEffect(() => {
    const saveOnPageExit = () => {
      if (!diagramHydrated.current) return
      void api
        .saveWorkflowDiagram(latestDiagramPayload.current, true)
        .catch(() => undefined)
    }
    window.addEventListener('pagehide', saveOnPageExit)
    return () => window.removeEventListener('pagehide', saveOnPageExit)
  }, [])

  // Best-effort flush on tab navigation/unmount, in addition to the debounced
  // autosave that normally completes after each edit.
  useEffect(
    () => () => {
      if (!diagramHydrated.current) return
      const payload = latestDiagramPayload.current
      diagramSaveQueue.current = diagramSaveQueue.current
        .catch(() => undefined)
        .then(async () => {
          await api.saveWorkflowDiagram(payload)
        })
        .catch(() => undefined)
    },
    []
  )

  // Debounce rapid drag/resize pointer updates, but serialize writes so an
  // older request can never overwrite a newer diagram snapshot.
  useEffect(() => {
    if (!diagramLoaded) return
    const payload: WorkflowDiagramUpdate = {
      node_ids: workflowIds,
      positions: nodePositions,
      scales: nodeScales,
      connections: workflowConnections
    }
    const saveVersion = ++diagramSaveVersion.current
    setDiagramSyncState('saving')
    const timer = window.setTimeout(() => {
      diagramSaveQueue.current = diagramSaveQueue.current
        .catch(() => undefined)
        .then(async () => {
          await api.saveWorkflowDiagram(payload)
        })
        .then(() => {
          if (saveVersion !== diagramSaveVersion.current) return
          setDiagramSyncState('saved')
          setCanvasError(current =>
            current.startsWith('Diagram save failed:') ? '' : current
          )
        })
        .catch(issue => {
          if (saveVersion !== diagramSaveVersion.current) return
          setDiagramSyncState('error')
          setCanvasError(
            issue instanceof Error
              ? 'Diagram save failed: ' + issue.message
              : 'Diagram save failed. Check the database connection.'
          )
        })
    }, 350)
    return () => window.clearTimeout(timer)
  }, [
    diagramLoaded,
    workflowIds,
    nodePositions,
    nodeScales,
    workflowConnections
  ])

  const startNodeResize = (
    event: ReactPointerEvent<HTMLDivElement>,
    agentId: string,
    scale: number
  ) => {
    if (!diagramLoaded || event.button !== 0) return
    activeNodeResize.current = {
      agentId,
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      startScale: scale
    }
    event.currentTarget.setPointerCapture(event.pointerId)
    event.preventDefault()
    event.stopPropagation()
  }
  const resizeNode = (event: ReactPointerEvent<HTMLDivElement>) => {
    const resize = activeNodeResize.current
    if (!resize || resize.pointerId !== event.pointerId) return
    const diagonalMovement =
      event.clientX - resize.startX + (event.clientY - resize.startY)
    const nextScale = Math.min(
      1.5,
      Math.max(
        0.7,
        Math.round(
          (resize.startScale + diagonalMovement / DIAGRAM_NODE_WIDTH) * 100
        ) / 100
      )
    )
    setNodeScales(current => ({ ...current, [resize.agentId]: nextScale }))
  }
  const stopNodeResize = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (activeNodeResize.current?.pointerId === event.pointerId)
      activeNodeResize.current = null
  }

  const openNew = (type: 'question' | 'specialist' = 'question') => {
    setEditingId(null)
    setNodeType(type)
    setName('')
    setRole('')
    setDescription('')
    setProviderType(
      providers.find(provider => provider.provider_type === 'openai')
        ?.provider_type ??
        providers[0]?.provider_type ??
        ''
    )
    setModelId('')
    setUserQuestion('')
    setSystemPrompt('')
    setWebResearchEnabled(true)
    setMaxResearchSearches(2)
    setResearchInstructions('')
    setError('')
    setFormOpen(true)
  }
  const openEdit = (agent: Agent) => {
    setEditingId(agent.id)
    setNodeType(agent.node_type ?? 'specialist')
    setName(agent.name)
    setRole(agent.role)
    setDescription(agent.description)
    const [prefix, ...parts] = agent.model.split('/')
    setProviderType(prefix)
    setModelId(parts.join('/'))
    setUserQuestion(agent.user_question ?? '')
    setSystemPrompt(agent.system_prompt)
    setWebResearchEnabled(agent.web_research_enabled ?? true)
    setMaxResearchSearches(agent.max_research_searches ?? 2)
    setResearchInstructions(agent.research_instructions ?? '')
    setError('')
    setFormOpen(true)
  }
  const closeForm = () => {
    setFormOpen(false)
    setEditingId(null)
    setError('')
  }

  const addToWorkflow = (agentId: string) => {
    if (!diagramLoaded) {
      setCanvasError(
        'The saved diagram is still loading. Please wait before editing it.'
      )
      return
    }
    const agent = agentById.get(agentId)
    if (!agent) return
    setCanvasError('')
    if (!isReady(agent)) {
      setCanvasError(
        'This agent is paused or its provider needs configuration.'
      )
      return
    }
    if (workflowIds.includes(agentId)) return
    if (workflowIds.length >= 12) {
      setCanvasError(
        'A workflow can contain at most 12 boxes, including its question/start box.'
      )
      return
    }
    if (agent.node_type === 'question') {
      const existingQuestion = workflowIds
        .map(id => agentById.get(id))
        .find(item => item?.node_type === 'question')
      if (existingQuestion) {
        setCanvasError('A workflow can have only one question node.')
        return
      }
      setWorkflowIds([agentId, ...workflowIds])
      return
    }
    // Specialists are added unconnected; the user draws every arrow manually.
    setWorkflowIds([...workflowIds, agentId])
  }

  const removeFromWorkflow = (agentId: string) => {
    setWorkflowIds(current => current.filter(id => id !== agentId))
    setWorkflowConnections(current =>
      current.filter(
        edge => edge.source_id !== agentId && edge.target_id !== agentId
      )
    )
  }

  const connectNodes = (sourceId: string, targetId: string) => {
    if (sourceId === targetId) {
      setCanvasError('A box cannot connect to itself.')
      return
    }
    const source = agentById.get(sourceId)
    const target = agentById.get(targetId)
    if (
      !source ||
      !target ||
      !workflowIds.includes(sourceId) ||
      !workflowIds.includes(targetId)
    )
      return
    if (target.node_type === 'question') {
      setCanvasError(
        'The question / start box cannot receive an incoming arrow.'
      )
      return
    }
    if (
      workflowConnections.some(
        edge => edge.source_id === sourceId && edge.target_id === targetId
      )
    ) {
      setCanvasError('Those boxes are already connected.')
      return
    }
    // Adding source → target would form a cycle when target can already reach source.
    const outgoing = new Map<string, string[]>()
    workflowConnections.forEach(edge => {
      const current = outgoing.get(edge.source_id) ?? []
      current.push(edge.target_id)
      outgoing.set(edge.source_id, current)
    })
    const pending = [targetId]
    const visited = new Set<string>()
    while (pending.length) {
      const current = pending.pop()!
      if (current === sourceId) {
        setCanvasError(
          'That arrow would create a loop. Choose a different target.'
        )
        return
      }
      if (visited.has(current)) continue
      visited.add(current)
      pending.push(...(outgoing.get(current) ?? []))
    }
    setCanvasError('')
    setWorkflowConnections(current => [
      ...current,
      { source_id: sourceId, target_id: targetId }
    ])
  }

  const startConnection = (
    event: ReactPointerEvent<HTMLButtonElement>,
    sourceId: string
  ) => {
    if (!diagramLoaded || event.button !== 0 || !boardRef.current) return
    event.preventDefault()
    event.stopPropagation()
    activeConnection.current = { sourceId, pointerId: event.pointerId }
    boardRef.current.setPointerCapture(event.pointerId)
    const bounds = boardRef.current.getBoundingClientRect()
    setConnectionDraft({
      sourceId,
      x: event.clientX - bounds.left,
      y: event.clientY - bounds.top
    })
    setCanvasError('')
  }

  const moveConnection = (event: ReactPointerEvent<HTMLDivElement>) => {
    const active = activeConnection.current
    if (!active || active.pointerId !== event.pointerId || !boardRef.current)
      return
    const bounds = boardRef.current.getBoundingClientRect()
    setConnectionDraft({
      sourceId: active.sourceId,
      x: event.clientX - bounds.left,
      y: event.clientY - bounds.top
    })
  }

  const finishConnection = (event: ReactPointerEvent<HTMLDivElement>) => {
    const active = activeConnection.current
    if (!active || active.pointerId !== event.pointerId) return
    const hit = document.elementFromPoint(event.clientX, event.clientY)
    const target = hit?.closest(
      '[data-connection-target]'
    ) as HTMLElement | null
    const targetId = target?.getAttribute('data-connection-target')
    if (targetId) connectNodes(active.sourceId, targetId)
    activeConnection.current = null
    setConnectionDraft(null)
  }

  const cancelConnection = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (activeConnection.current?.pointerId === event.pointerId) {
      activeConnection.current = null
      setConnectionDraft(null)
    }
  }

  const removeConnection = (sourceId: string, targetId: string) => {
    setWorkflowConnections(current =>
      current.filter(
        edge => !(edge.source_id === sourceId && edge.target_id === targetId)
      )
    )
  }

  const handleDragStart = (event: DragEvent<HTMLElement>, agentId: string) => {
    event.dataTransfer.setData('text/plain', agentId)
    event.dataTransfer.effectAllowed = 'copy'
  }
  const allowDrop = (event: DragEvent<HTMLElement>) => {
    event.preventDefault()
    event.dataTransfer.dropEffect = 'copy'
  }
  const handleCanvasDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    if (!diagramLoaded) {
      setCanvasError(
        'Wait until the database-saved diagram has loaded before editing it.'
      )
      return
    }
    const agentId = event.dataTransfer.getData('text/plain')
    if (!agentId || !boardRef.current) return
    const bounds = boardRef.current.getBoundingClientRect()
    const position = {
      x: Math.max(24, event.clientX - bounds.left - DIAGRAM_NODE_WIDTH / 2),
      y: Math.max(24, event.clientY - bounds.top - 145)
    }
    setNodePositions(current => ({ ...current, [agentId]: position }))
    if (!workflowIds.includes(agentId)) addToWorkflow(agentId)
  }
  const startNodeMove = (
    event: ReactPointerEvent<HTMLElement>,
    agentId: string,
    index: number
  ) => {
    if (
      !diagramLoaded ||
      event.button !== 0 ||
      (event.target as HTMLElement).closest(
        'button, .workflow-node-resize-grip'
      )
    )
      return
    if (!boardRef.current) return
    const bounds = boardRef.current.getBoundingClientRect()
    const position = positionFor(agentId, index)
    activeNodeDrag.current = {
      agentId,
      pointerId: event.pointerId,
      offsetX: event.clientX - bounds.left - position.x,
      offsetY: event.clientY - bounds.top - position.y
    }
    event.currentTarget.setPointerCapture(event.pointerId)
    event.preventDefault()
  }
  const moveNode = (event: ReactPointerEvent<HTMLElement>) => {
    const drag = activeNodeDrag.current
    if (!drag || drag.pointerId !== event.pointerId || !boardRef.current) return
    const bounds = boardRef.current.getBoundingClientRect()
    setNodePositions(current => ({
      ...current,
      [drag.agentId]: {
        x: Math.max(24, event.clientX - bounds.left - drag.offsetX),
        y: Math.max(24, event.clientY - bounds.top - drag.offsetY)
      }
    }))
  }
  const stopNodeMove = (event: ReactPointerEvent<HTMLElement>) => {
    if (activeNodeDrag.current?.pointerId === event.pointerId)
      activeNodeDrag.current = null
  }
  const resetDiagramLayout = () => setNodePositions({})

  const submitAgent = async (event: FormEvent) => {
    event.preventDefault()
    if (!diagramLoaded) {
      setError(
        'Wait until the saved diagram has loaded from the database before creating a box.'
      )
      return
    }
    setCreating(true)
    setError('')
    try {
      const normalizedModelId = modelId.trim().replace(/^\/+|\/+$/g, '')
      if (!providerType) throw new Error('Select a provider.')
      if (!normalizedModelId) throw new Error('Enter a model ID.')
      if (
        normalizedModelId
          .toLowerCase()
          .startsWith(providerType.toLowerCase() + '/')
      ) {
        throw new Error(
          'Enter only the model ID, without repeating the provider prefix.'
        )
      }
      if (nodeType === 'question' && userQuestion.trim().length < 2) {
        throw new Error('Enter the user question for the starting node.')
      }
      const currentHasQuestion = workflowIds.some(
        id => agentById.get(id)?.node_type === 'question'
      )
      const addingWillIncreaseWorkflow =
        nodeType === 'specialist' || !currentHasQuestion
      if (
        !editingId &&
        addingWillIncreaseWorkflow &&
        workflowIds.length >= 12
      ) {
        throw new Error(
          'A workflow can contain at most 12 boxes, including its question/start box.'
        )
      }
      const model = providerType + '/' + normalizedModelId
      const existingAgent = editingId ? agentById.get(editingId) : undefined
      const payload = {
        name,
        role,
        description,
        model,
        system_prompt: systemPrompt,
        node_type: nodeType,
        user_question: nodeType === 'question' ? userQuestion.trim() : null,
        web_research_enabled: webResearchEnabled,
        max_research_searches: maxResearchSearches,
        research_instructions:
          nodeType === 'question' ? researchInstructions.trim() : '',
        enabled: existingAgent?.enabled ?? true
      }
      const saved = editingId
        ? await api.updateAgent(editingId, payload)
        : await api.createAgent(payload)
      closeForm()
      await onChanged()
      if (!editingId) {
        if (nodeType === 'question') {
          const previousQuestion = workflowAgents.find(
            agent => agent.node_type === 'question'
          )
          if (previousQuestion) {
            setWorkflowConnections(current =>
              current.filter(
                edge =>
                  edge.source_id !== previousQuestion.id &&
                  edge.target_id !== previousQuestion.id
              )
            )
          }
          setWorkflowIds(current => [
            saved.id,
            ...current.filter(id => agentById.get(id)?.node_type !== 'question')
          ])
        } else {
          setWorkflowIds(current =>
            current.includes(saved.id) ? current : [...current, saved.id]
          )
        }
      }
      const selectedProvider = providers.find(
        item => item.provider_type === providerType
      )
      if (
        !editingId &&
        selectedProvider &&
        selectedProvider.provider_type !== 'ollama' &&
        !selectedProvider.has_api_key
      ) {
        setKeyDialogProvider(selectedProvider)
        setProviderKey('')
        setProviderKeyError('')
      }
    } catch (issue) {
      setError(
        issue instanceof Error ? issue.message : 'Could not save the agent.'
      )
    } finally {
      setCreating(false)
    }
  }

  const submitProviderKey = async (event: FormEvent) => {
    event.preventDefault()
    if (!keyDialogProvider || !providerKey.trim()) return
    setSavingProviderKey(true)
    setProviderKeyError('')
    try {
      await onSaveKey(keyDialogProvider.id, providerKey.trim())
      setKeyDialogProvider(null)
      setProviderKey('')
    } catch (issue) {
      setProviderKeyError(
        issue instanceof Error ? issue.message : 'Could not save API key.'
      )
    } finally {
      setSavingProviderKey(false)
    }
  }

  const launchWorkflow = async () => {
    setCanvasError('')
    if (!diagramLoaded || diagramSyncState !== 'saved') {
      setCanvasError(
        'Wait until the diagram has finished saving to the database before running it.'
      )
      return
    }
    if (!hasValidRoot) {
      setCanvasError('Add one valid question / start box to the diagram.')
      return
    }
    if (graphError) {
      setCanvasError(graphError)
      return
    }
    if (!workflowReady) {
      setCanvasError(
        'One or more workflow boxes are paused or their providers need configuration.'
      )
      return
    }
    setRunning(true)
    try {
      await onRun({
        agent_ids: workflowIds,
        connections: workflowConnections,
        max_tokens: maxTokens
      })
    } catch (issue) {
      setCanvasError(
        issue instanceof Error
          ? issue.message
          : 'The workflow could not be started.'
      )
    } finally {
      setRunning(false)
    }
  }

  return (
    <>
      <PageTitle
        eyebrow='VISUAL AGENT BUILDER'
        title='Agent workflow'
        description='Arrange agent nodes on a freeform grid and connect them with execution arrows.'
        action={
          <button
            className='button button-primary'
            disabled={!diagramLoaded}
            onClick={() => openNew('question')}
          >
            <Plus size={16} /> New agent
          </button>
        }
      />

      {keyDialogProvider && (
        <div className='modal-backdrop' role='presentation'>
          <form
            className='panel key-dialog'
            role='dialog'
            aria-modal='true'
            aria-labelledby='save-provider-key-title'
            onSubmit={submitProviderKey}
          >
            <div className='panel-heading'>
              <div>
                <div className='eyebrow'>MODEL CREDENTIAL</div>
                <h2 id='save-provider-key-title'>
                  {keyDialogProvider.has_api_key
                    ? 'Replace saved API key?'
                    : 'Save an API key?'}
                </h2>
              </div>
              <button
                type='button'
                className='icon-button'
                onClick={() => {
                  setKeyDialogProvider(null)
                  setProviderKey('')
                }}
                aria-label='Close key dialog'
              >
                <X size={17} />
              </button>
            </div>
            <p className='panel-description'>
              Save a key for {keyDialogProvider.name}. It will be encrypted and
              available from the Providers section.{' '}
              {keyDialogProvider.has_api_key
                ? 'Saving will replace the current key.'
                : 'You can skip this and add a key later.'}
            </p>
            <label className='field-label'>API key</label>
            <input
              required
              type='password'
              autoComplete='new-password'
              value={providerKey}
              onChange={event => setProviderKey(event.target.value)}
              placeholder='Paste provider API key'
            />
            {providerKeyError && (
              <div className='inline-error'>{providerKeyError}</div>
            )}
            <div className='form-footer'>
              <button
                type='button'
                className='button button-secondary button-small'
                onClick={() => {
                  setKeyDialogProvider(null)
                  setProviderKey('')
                }}
              >
                Not now
              </button>
              <button
                className='button button-primary button-small'
                disabled={savingProviderKey}
              >
                {savingProviderKey ? (
                  <LoaderCircle className='spin' size={14} />
                ) : (
                  <Check size={14} />
                )}{' '}
                Save API key
              </button>
            </div>
          </form>
        </div>
      )}

      {formOpen && (
        <form className='panel agent-form' onSubmit={submitAgent}>
          <div className='panel-heading'>
            <div>
              <div className='eyebrow'>
                {editingId ? 'EDIT WORKFLOW BOX' : 'CREATE WORKFLOW BOX'}
              </div>
              <h2>{editingId ? 'Edit agent' : 'Create an agent box'}</h2>
            </div>
            <button
              type='button'
              className='icon-button'
              onClick={closeForm}
              aria-label='Close agent form'
            >
              <X size={17} />
            </button>
          </div>
          {!editingId && (
            <div className='node-type-picker'>
              <button
                type='button'
                className={
                  nodeType === 'question'
                    ? 'node-type-option selected'
                    : 'node-type-option'
                }
                onClick={() => setNodeType('question')}
              >
                <strong>Question / start box</strong>
                <small>
                  Contains the user question. It starts the workflow and cannot
                  receive an arrow.
                </small>
              </button>
              <button
                type='button'
                className={
                  nodeType === 'specialist'
                    ? 'node-type-option selected'
                    : 'node-type-option'
                }
                onClick={() => setNodeType('specialist')}
              >
                <strong>Specialist box</strong>
                <small>
                  Can receive answer + context from several boxes, then pass it
                  to other specialists.
                </small>
              </button>
            </div>
          )}
          {editingId && (
            <div className='workflow-type-note'>
              {nodeType === 'question'
                ? 'Question / start box · source only; cannot receive an incoming arrow'
                : 'Specialist box · can receive and send multiple arrows'}
            </div>
          )}
          <div className='form-grid'>
            <div>
              <label className='field-label'>Agent name</label>
              <input
                required
                minLength={2}
                value={name}
                onChange={event => setName(event.target.value)}
                placeholder='Financial analyst'
              />
            </div>
            <div>
              <label className='field-label'>Specialist role</label>
              <input
                required
                minLength={2}
                value={role}
                onChange={event => setRole(event.target.value)}
                placeholder='Financial analysis'
              />
            </div>
            <div>
              <label className='field-label'>Provider</label>
              <select
                required
                value={providerType}
                onChange={event => setProviderType(event.target.value)}
              >
                {providers.map(provider => (
                  <option key={provider.id} value={provider.provider_type}>
                    {provider.name} ({provider.provider_type})
                    {!provider.enabled ? ' — disabled' : ''}
                  </option>
                ))}
              </select>
              <small>Choose the service that hosts this agent's model.</small>
            </div>
            <div>
              <label className='field-label'>Model ID</label>
              <input
                required
                value={modelId}
                onChange={event => setModelId(event.target.value)}
                placeholder='Enter model ID'
              />
              <small>Enter the upstream model ID only.</small>
            </div>
            <div className='span-two model-preview'>
              <span>Final model identifier</span>
              <code>
                {modelId.trim()
                  ? providerType + '/' + modelId.trim()
                  : 'Enter a model ID to preview'}
              </code>
              <small>The provider prefix is added automatically.</small>
            </div>
            <div className='span-two'>
              <label className='field-label'>Short description</label>
              <input
                value={description}
                onChange={event => setDescription(event.target.value)}
                placeholder='What this agent is responsible for'
              />
            </div>
            {nodeType === 'question' && (
              <div className='span-two'>
                <label className='field-label'>User question</label>
                <textarea
                  required
                  rows={4}
                  maxLength={20000}
                  value={userQuestion}
                  onChange={event => setUserQuestion(event.target.value)}
                  placeholder='What should this workflow investigate or accomplish?'
                />
              </div>
            )}
            <div className='span-two'>
              <label className='field-label'>System instructions</label>
              <textarea
                required
                rows={4}
                value={systemPrompt}
                onChange={event => setSystemPrompt(event.target.value)}
                placeholder="Define the agent's behavior, expertise, and output expectations."
              />
            </div>
            <div className='research-profile'>
              <div className='research-profile-heading'>
                <label className='switch-label'>
                  <input
                    type='checkbox'
                    checked={webResearchEnabled}
                    onChange={event =>
                      setWebResearchEnabled(event.target.checked)
                    }
                  />
                  <span>Allow search</span>
                </label>
                <small>
                  This agent can plan its own web searches, review evidence, and
                  decide whether to search again.
                </small>
              </div>
              <div>
                <label className='field-label'>Maximum searches</label>
                <select
                  value={maxResearchSearches}
                  disabled={!webResearchEnabled}
                  onChange={event =>
                    setMaxResearchSearches(Number(event.target.value))
                  }
                >
                  <option value={1}>1 search</option>
                  <option value={2}>2 searches</option>
                  <option value={3}>3 searches</option>
                  <option value={4}>4 searches</option>
                </select>
              </div>
              {nodeType === 'question' && (
                <div className='research-guidance'>
                  <label className='field-label'>
                    Research instructions <span>(optional)</span>
                  </label>
                  <textarea
                    rows={3}
                    maxLength={2000}
                    value={researchInstructions}
                    onChange={event =>
                      setResearchInstructions(event.target.value)
                    }
                    placeholder='Prioritize primary sources, official documentation, or peer-reviewed research.'
                  />
                </div>
              )}
            </div>
          </div>
          {error && <div className='inline-error'>{error}</div>}
          <div className='form-footer'>
            <span>
              {nodeType === 'question'
                ? 'This box starts the arrow workflow.'
                : 'This box can be moved to any position after the start box.'}
            </span>
            <div className='button-row'>
              <button
                type='button'
                className='button button-secondary button-small'
                onClick={closeForm}
              >
                Cancel
              </button>
              <button
                className='button button-primary button-small'
                disabled={creating}
              >
                {creating ? (
                  <LoaderCircle className='spin' size={14} />
                ) : (
                  <Check size={14} />
                )}{' '}
                {editingId ? 'Save agent' : 'Create and add box'}
              </button>
            </div>
          </div>
        </form>
      )}

      <div className='workflow-builder-layout'>
        <section className='panel workflow-canvas-panel'>
          <div className='panel-heading'>
            <div>
              <div className='eyebrow'>01 / WORKFLOW DIAGRAM</div>
              <h2>Connected workflow</h2>
            </div>
            <div className='workflow-board-actions'>
              <span className='count-bubble'>{workflowIds.length} / 12</span>
              <button
                type='button'
                className='button button-secondary button-small'
                onClick={resetDiagramLayout}
              >
                Reset layout
              </button>
            </div>
          </div>
          <p className='panel-description'>
            Arrange the boxes freely. Drag a right-side output dot to a
            specialist's left-side input dot to draw an arrow. One box can feed
            many specialists, and specialists can combine multiple incoming
            answers + context.
          </p>
          {canvasError && (
            <div className='alert alert-warning'>
              <CircleHelp size={16} />
              {canvasError}
            </div>
          )}
          <div
            className='workflow-canvas-viewport'
            onDragOver={allowDrop}
            onDrop={handleCanvasDrop}
          >
            <div
              className='workflow-canvas-board'
              ref={boardRef}
              style={{ width: diagramSize.width, height: diagramSize.height }}
              onPointerMove={moveConnection}
              onPointerUp={finishConnection}
              onPointerCancel={cancelConnection}
            >
              {(workflowConnections.length > 0 || connectionDraft) && (
                <svg
                  className='workflow-connectors'
                  width={diagramSize.width}
                  height={diagramSize.height}
                  viewBox={`0 0 ${diagramSize.width} ${diagramSize.height}`}
                >
                  <defs>
                    <marker
                      id='workflow-arrowhead'
                      markerWidth='12'
                      markerHeight='12'
                      refX='9'
                      refY='6'
                      orient='auto'
                      markerUnits='userSpaceOnUse'
                    >
                      <path d='M 1 1 L 10 6 L 1 11 z' fill='#a7baff' />
                    </marker>
                  </defs>
                  {workflowConnections.map(edge => {
                    const fromIndex = workflowAgents.findIndex(
                      agent => agent.id === edge.source_id
                    )
                    const toIndex = workflowAgents.findIndex(
                      agent => agent.id === edge.target_id
                    )
                    if (fromIndex < 0 || toIndex < 0) return null
                    const from = positionFor(edge.source_id, fromIndex)
                    const to = positionFor(edge.target_id, toIndex)
                    const fromScale = scaleFor(edge.source_id)
                    const toScale = scaleFor(edge.target_id)
                    const startX = from.x + DIAGRAM_NODE_WIDTH * fromScale
                    const endX = to.x
                    const startY = from.y + DIAGRAM_NODE_ANCHOR_Y * fromScale
                    const endY = to.y + DIAGRAM_NODE_ANCHOR_Y * toScale
                    const direction = endX >= startX ? 1 : -1
                    const curve = Math.max(76, Math.abs(endX - startX) * 0.46)
                    const pathData = `M ${startX} ${startY} C ${
                      startX + curve * direction
                    } ${startY}, ${
                      endX - curve * direction
                    } ${endY}, ${endX} ${endY}`
                    return (
                      <g key={edge.source_id + '→' + edge.target_id}>
                        <path
                          d={pathData}
                          fill='none'
                          stroke='#91a8e8'
                          strokeWidth='2.2'
                          strokeOpacity='.95'
                          markerEnd='url(#workflow-arrowhead)'
                          pointerEvents='none'
                        />
                        <path
                          d={pathData}
                          fill='none'
                          stroke='transparent'
                          strokeWidth='18'
                          style={{ pointerEvents: 'stroke', cursor: 'pointer' }}
                          role='button'
                          tabIndex={0}
                          aria-label={`Remove arrow from ${
                            agentById.get(edge.source_id)?.name ?? 'source'
                          } to ${
                            agentById.get(edge.target_id)?.name ?? 'specialist'
                          }`}
                          onClick={() =>
                            removeConnection(edge.source_id, edge.target_id)
                          }
                          onKeyDown={event => {
                            if (
                              event.key === 'Enter' ||
                              event.key === 'Backspace' ||
                              event.key === 'Delete'
                            ) {
                              event.preventDefault()
                              removeConnection(edge.source_id, edge.target_id)
                            }
                          }}
                        />
                        <text
                          x={(startX + endX) / 2}
                          y={(startY + endY) / 2 - 13}
                          textAnchor='middle'
                          className='workflow-connector-label'
                          pointerEvents='none'
                        >
                          ANSWER + CONTEXT
                        </text>
                      </g>
                    )
                  })}
                  {connectionDraft &&
                    (() => {
                      const sourceIndex = workflowAgents.findIndex(
                        agent => agent.id === connectionDraft.sourceId
                      )
                      if (sourceIndex < 0) return null
                      const source = positionFor(
                        connectionDraft.sourceId,
                        sourceIndex
                      )
                      const sourceScale = scaleFor(connectionDraft.sourceId)
                      const startX = source.x + DIAGRAM_NODE_WIDTH * sourceScale
                      const startY =
                        source.y + DIAGRAM_NODE_ANCHOR_Y * sourceScale
                      const endX = connectionDraft.x
                      const endY = connectionDraft.y
                      const direction = endX >= startX ? 1 : -1
                      const curve = Math.max(76, Math.abs(endX - startX) * 0.46)
                      return (
                        <path
                          d={`M ${startX} ${startY} C ${
                            startX + curve * direction
                          } ${startY}, ${
                            endX - curve * direction
                          } ${endY}, ${endX} ${endY}`}
                          fill='none'
                          stroke='#c4d1ff'
                          strokeWidth='2'
                          strokeDasharray='7 6'
                          markerEnd='url(#workflow-arrowhead)'
                          pointerEvents='none'
                        />
                      )
                    })()}
                </svg>
              )}
              {!workflowAgents.length && (
                <div className='workflow-empty'>
                  <Bot size={32} />
                  <strong>Your diagram starts here</strong>
                  <span>
                    Drag a question / start box from the library onto this grid.
                  </span>
                </div>
              )}
              {workflowAgents.map((agent, index) => {
                const position = positionFor(agent.id, index)
                const scale = scaleFor(agent.id)
                return (
                  <article
                    key={agent.id}
                    className={
                      'workflow-node workflow-diagram-node ' +
                      (agent.node_type === 'question'
                        ? 'workflow-node-question'
                        : 'workflow-node-specialist') +
                      (!isReady(agent) ? ' workflow-node-unready' : '')
                    }
                    style={{
                      left: position.x,
                      top: position.y,
                      transform: `scale(${scale})`,
                      transformOrigin: 'top left'
                    }}
                    onPointerDown={event =>
                      startNodeMove(event, agent.id, index)
                    }
                    onPointerMove={moveNode}
                    onPointerUp={stopNodeMove}
                    onPointerCancel={stopNodeMove}
                  >
                    {agent.node_type === 'specialist' && (
                      <button
                        type='button'
                        className='workflow-connection-port workflow-port-input'
                        data-connection-target={agent.id}
                        aria-label={`Connect an incoming arrow to ${agent.name}`}
                        title='Drop an arrow here to pass answer + context into this specialist'
                      >
                        <span />
                      </button>
                    )}
                    <button
                      type='button'
                      className='workflow-connection-port workflow-port-output'
                      aria-label={`Drag an arrow out of ${agent.name}`}
                      title='Drag from here to one or more specialist input dots'
                      onPointerDown={event => startConnection(event, agent.id)}
                    >
                      <span />
                    </button>
                    <div className='workflow-node-top'>
                      <span className='workflow-node-index'>
                        {String(index + 1).padStart(2, '0')}
                      </span>
                      <span className='workflow-node-type'>
                        {agent.node_type === 'question'
                          ? 'QUESTION / START · SOURCE'
                          : 'SPECIALIST'}
                      </span>
                      <Status good={isReady(agent)}>
                        {isReady(agent) ? 'Ready' : 'Needs setup'}
                      </Status>
                      <div
                        className='workflow-node-resize-grip'
                        role='slider'
                        tabIndex={0}
                        aria-label={`Resize ${agent.name}`}
                        aria-valuemin={70}
                        aria-valuemax={150}
                        aria-valuenow={Math.round(scale * 100)}
                        aria-valuetext={`${Math.round(
                          scale * 100
                        )} percent size`}
                        title={`Drag corner to resize ${
                          agent.name
                        } · ${Math.round(scale * 100)}%`}
                        onPointerDown={event =>
                          startNodeResize(event, agent.id, scale)
                        }
                        onPointerMove={resizeNode}
                        onPointerUp={stopNodeResize}
                        onPointerCancel={stopNodeResize}
                        onKeyDown={event => {
                          if (
                            event.key === 'ArrowUp' ||
                            event.key === 'ArrowRight'
                          ) {
                            event.preventDefault()
                            setNodeScales(current => ({
                              ...current,
                              [agent.id]: Math.min(
                                1.5,
                                Math.round(
                                  ((current[agent.id] ?? 1) + 0.1) * 100
                                ) / 100
                              )
                            }))
                          } else if (
                            event.key === 'ArrowDown' ||
                            event.key === 'ArrowLeft'
                          ) {
                            event.preventDefault()
                            setNodeScales(current => ({
                              ...current,
                              [agent.id]: Math.max(
                                0.7,
                                Math.round(
                                  ((current[agent.id] ?? 1) - 0.1) * 100
                                ) / 100
                              )
                            }))
                          }
                        }}
                      />
                    </div>
                    <div className='workflow-node-title'>
                      <Bot size={19} />
                      <div>
                        <strong>{agent.name}</strong>
                        <span>{agent.role}</span>
                      </div>
                      <div className='workflow-node-actions'>
                        <button
                          type='button'
                          className='text-button'
                          onClick={() => openEdit(agent)}
                        >
                          Edit
                        </button>
                        <button
                          type='button'
                          className='icon-button danger'
                          title='Remove from workflow'
                          onClick={() => removeFromWorkflow(agent.id)}
                        >
                          <X size={15} />
                        </button>
                      </div>
                    </div>
                    {agent.description && <p>{agent.description}</p>}
                    <div className='workflow-node-meta'>
                      <span>
                        {providerFor(agent)?.name ?? agent.model.split('/')[0]}
                      </span>
                      <code>{agent.model.split('/').slice(1).join('/')}</code>
                      <span>
                        {agent.web_research_enabled
                          ? 'Search · up to ' +
                            agent.max_research_searches +
                            'x'
                          : 'Search disabled'}
                      </span>
                    </div>
                    {agent.node_type === 'question' && (
                      <div className='workflow-user-question'>
                        <small>USER QUESTION</small>
                        <p>{agent.user_question}</p>
                        <span>
                          Source node · cannot receive an incoming arrow
                        </span>
                      </div>
                    )}
                    <div className='workflow-node-foot'>
                      <span>Drag this box to move it</span>
                      {agent.web_research_enabled && (
                        <span>Independent research</span>
                      )}
                    </div>
                  </article>
                )
              })}
            </div>
          </div>
          <small
            className={
              diagramSyncState === 'error' || graphError
                ? 'workflow-graph-status workflow-graph-warning'
                : 'workflow-graph-status'
            }
          >
            {diagramSyncState === 'loading'
              ? 'Loading your saved diagram from the database…'
              : diagramSyncState === 'saving'
              ? 'Saving diagram to database…'
              : diagramSyncState === 'error'
              ? 'Diagram is not saved. Check the connection and edit again after it loads.'
              : graphError ||
                'Saved in database · ' +
                  workflowConnections.length +
                  ' manual arrow' +
                  (workflowConnections.length === 1 ? '' : 's') +
                  ' · drag an output dot to another specialist, or click an arrow to remove it'}
          </small>
          <div className='workflow-run-footer'>
            <div>
              <label className='field-label'>Maximum output tokens</label>
              <select
                value={maxTokens}
                onChange={event => setMaxTokens(Number(event.target.value))}
              >
                <option value={512}>512</option>
                <option value={1200}>1,200</option>
                <option value={2048}>2,048</option>
                <option value={4096}>4,096</option>
              </select>
            </div>
            <button
              type='button'
              className='button button-primary run-button'
              disabled={running || !workflowReady}
              onClick={() => void launchWorkflow()}
            >
              {running ? (
                <>
                  <LoaderCircle className='spin' size={17} /> Running workflow…
                </>
              ) : (
                <>
                  <Zap size={17} /> Run workflow <ArrowRight size={16} />
                </>
              )}
            </button>
          </div>
          <small className='privacy-note'>
            <ShieldCheck size={13} /> Draw each arrow manually. Every connected
            specialist receives the source answer and inherited working context;
            merge boxes receive context from every connected parent. Click an
            arrow to remove it.
          </small>
        </section>

        <aside className='panel workflow-library'>
          <div className='panel-heading'>
            <div>
              <div className='eyebrow'>02 / AGENT LIBRARY</div>
              <h2>Available boxes</h2>
            </div>
            <span className='count-bubble'>{agents.length}</span>
          </div>
          <p className='panel-description'>
            Drag a card onto the grid or add it here. Then draw arrows between
            the circular ports to choose exactly which specialists receive each
            answer + context.
          </p>
          <div className='workflow-library-create-actions'>
            <button
              type='button'
              className='button button-primary button-small workflow-create-button'
              disabled={!diagramLoaded}
              onClick={() => openNew('question')}
            >
              <Plus size={14} /> Create question / start box
            </button>
            <button
              type='button'
              className='button button-secondary button-small workflow-create-button'
              disabled={!diagramLoaded}
              onClick={() => openNew('specialist')}
            >
              <Plus size={14} /> Create specialist box
            </button>
          </div>
          <div className='workflow-library-list'>
            {agents.length ? (
              agents.map(agent => (
                <div
                  className={
                    'workflow-library-item ' +
                    (!isReady(agent) ? 'workflow-library-unready' : '')
                  }
                  key={agent.id}
                  draggable
                  onDragStart={event => handleDragStart(event, agent.id)}
                >
                  <div className='workflow-library-main'>
                    <span
                      className={
                        agent.node_type === 'question'
                          ? 'workflow-library-mark question'
                          : 'workflow-library-mark'
                      }
                    >
                      <Bot size={15} />
                    </span>
                    <div>
                      <strong>{agent.name}</strong>
                      <small>
                        {agent.node_type === 'question'
                          ? 'Question / start box'
                          : agent.role}
                      </small>
                    </div>
                  </div>
                  <div className='workflow-library-actions'>
                    <button
                      type='button'
                      className='text-button'
                      onClick={() => openEdit(agent)}
                    >
                      Edit
                    </button>
                    <button
                      type='button'
                      className='text-button'
                      onClick={() => onToggle(agent)}
                    >
                      {agent.enabled ? 'Pause' : 'Enable'}
                    </button>
                    <button
                      type='button'
                      className='text-button'
                      onClick={() => addToWorkflow(agent.id)}
                      disabled={
                        !isReady(agent) || workflowIds.includes(agent.id)
                      }
                    >
                      {workflowIds.includes(agent.id) ? 'Added' : 'Add'}
                    </button>
                    <button
                      type='button'
                      className='icon-button danger'
                      aria-label={'Delete ' + agent.name}
                      onClick={async () => {
                        const deleted = await onDelete(agent.id)
                        if (deleted) removeFromWorkflow(agent.id)
                      }}
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                  {!isReady(agent) && (
                    <small className='workflow-library-warning'>
                      Paused or provider not configured
                    </small>
                  )}
                </div>
              ))
            ) : (
              <Empty
                icon={<Bot size={22} />}
                title='No agents created'
                detail='Create a question box to start, then add specialist boxes to continue the workflow.'
              />
            )}
          </div>
        </aside>
      </div>
    </>
  )
}

function RunsPage ({ runs }: { runs: Run[] }) {
  const [selectedId, setSelectedId] = useState(runs[0]?.id ?? '')
  const current = runs.find(run => run.id === selectedId) ?? runs[0]
  useEffect(() => {
    if (!runs.some(run => run.id === selectedId))
      setSelectedId(runs[0]?.id ?? '')
  }, [runs, selectedId])
  return (
    <>
      <PageTitle
        eyebrow='EXECUTION LOG'
        title='Run history'
        description='Inspect completed tasks, agent contributions, model choices, and execution timings.'
      />
      {!runs.length ? (
        <Empty
          icon={<Activity size={24} />}
          title='No execution history'
          detail='When you launch a task, its result and per-agent trace will be saved here.'
        />
      ) : (
        <div className='runs-layout'>
          <section className='panel run-list-panel'>
            <div className='panel-heading'>
              <div>
                <div className='eyebrow'>RECENT EXECUTIONS</div>
                <h2>{runs.length} runs</h2>
              </div>
            </div>
            {runs.map(run => (
              <button
                className={
                  'run-list-item ' +
                  (current?.id === run.id ? 'run-list-selected' : '')
                }
                key={run.id}
                onClick={() => setSelectedId(run.id)}
              >
                <div className='run-list-main'>
                  <strong>{run.prompt}</strong>
                  <small>{new Date(run.created_at).toLocaleString()}</small>
                </div>
                <div className='run-list-meta'>
                  <span className='strategy-tag'>
                    {run.strategy === 'workflow'
                      ? 'Arrow workflow'
                      : run.strategy}
                  </span>
                  <Status good={run.status === 'completed'}>
                    {run.status}
                  </Status>
                </div>
              </button>
            ))}
          </section>
          {current && (
            <section className='panel run-detail'>
              <div className='panel-heading'>
                <div>
                  <div className='eyebrow'>RUN DETAIL</div>
                  <h2>Execution trace</h2>
                </div>
                <Status good={current.status === 'completed'}>
                  {current.status}
                </Status>
              </div>
              <div className='run-prompt'>
                <span>ORIGINAL TASK</span>
                <p>{current.prompt}</p>
              </div>
              <div className='run-detail-meta'>
                <span>
                  <Workflow size={14} />{' '}
                  {current.strategy === 'workflow'
                    ? 'Arrow workflow'
                    : current.strategy}
                </span>
                <span>
                  <Bot size={14} /> {current.steps.length} agent steps
                </span>
                <span>
                  <Activity size={14} />{' '}
                  {new Date(current.created_at).toLocaleString()}
                </span>
              </div>
              <div className='trace-heading'>AGENT CONTRIBUTIONS</div>
              {current.steps.map((step, index) => (
                <div className='trace-item' key={step.id}>
                  <div className='trace-step-no'>
                    {String(index + 1).padStart(2, '0')}
                  </div>
                  <div className='trace-content'>
                    <div className='trace-title'>
                      <strong>{step.agent_name}</strong>
                      <span>
                        Provider: {step.model.split('/', 1)[0]} · Model ID:{' '}
                        {step.model.split('/').slice(1).join('/')}
                      </span>
                      <Status good={step.status === 'completed'}>
                        {step.phase}
                      </Status>
                    </div>
                    <details className='trace-input'>
                      <summary>Prompt and context sources</summary>
                      <pre>
                        {step.input_summary || 'No input summary recorded.'}
                      </pre>
                    </details>
                    {step.output ? (
                      <p>{step.output}</p>
                    ) : (
                      <p className='trace-error'>{step.error || 'No output'}</p>
                    )}
                    <small>{step.duration_ms.toLocaleString()} ms</small>
                  </div>
                </div>
              ))}
              {current.result && (
                <div className='final-result'>
                  <div className='eyebrow'>FINAL RESULT</div>
                  <pre>{current.result}</pre>
                </div>
              )}
            </section>
          )}
        </div>
      )}
    </>
  )
}

export default App
