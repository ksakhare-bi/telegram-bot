import { useEffect, useState } from 'react'
import {
  Activity,
  Clock,
  Download,
  ExternalLink,
  Eye,
  Globe,
  History,
  Mail,
  MessageSquare,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
  Trash2,
} from 'lucide-react'

const API_BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')

async function apiFetch(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`)
  return data
}

function RunResultsCard({
  run,
  answerText,
  digestText,
  emailTo,
  setEmailTo,
  loading,
  onDigest,
  onEmail,
}) {
  if (!run) {
    return (
      <div className="rounded-xl border border-neutral-200 bg-white px-6 py-12 text-center text-sm text-neutral-400">
        No results yet. Run a task above or pick a past run from History.
      </div>
    )
  }

  return (
    <section className="min-w-0 space-y-4 overflow-hidden rounded-xl border border-neutral-200 bg-white p-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-neutral-100 pb-3">
        <div className="min-w-0 flex-1">
          <h2 className="break-all text-base font-semibold text-neutral-950">
            #{run.id} — {run.query}
          </h2>
          <p className="text-xs text-neutral-500">
            {run.kind} • {run.results.length} items • {run.created_at}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <a
            href={`${API_BASE}/api/export/${run.id}?fmt=csv`}
            className="inline-flex items-center gap-1 rounded-lg border border-neutral-200 bg-white px-2.5 py-1.5 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
          >
            <Download className="h-3.5 w-3.5" /> CSV
          </a>
          <a
            href={`${API_BASE}/api/export/${run.id}?fmt=xlsx`}
            className="inline-flex items-center gap-1 rounded-lg border border-neutral-200 bg-white px-2.5 py-1.5 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
          >
            <Download className="h-3.5 w-3.5" /> Excel
          </a>
          <button
            onClick={onDigest}
            disabled={loading}
            className="inline-flex items-center gap-1 rounded-lg border border-neutral-200 bg-white px-2.5 py-1.5 text-xs font-medium text-neutral-700 hover:bg-neutral-100 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" /> Digest
          </button>
        </div>
      </div>

      <div className="flex flex-col gap-2 sm:flex-row">
        <input
          value={emailTo}
          onChange={(e) => setEmailTo(e.target.value)}
          placeholder="Recipient email (optional if GMAIL_ADDRESS is set)"
          className="min-w-0 flex-1 rounded-lg border border-neutral-200 bg-neutral-50 px-3 py-1.5 text-xs focus:border-neutral-950 focus:bg-white focus:outline-none"
        />
        <button
          onClick={onEmail}
          disabled={loading}
          className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg bg-neutral-950 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
        >
          <Mail className="h-3.5 w-3.5" /> Email Results
        </button>
      </div>

      {answerText && (
        <div
          className="whitespace-pre-wrap rounded-lg border border-neutral-200 bg-neutral-50 p-4 text-sm leading-relaxed text-neutral-800"
          dangerouslySetInnerHTML={{ __html: answerText }}
        />
      )}

      {digestText && (
        <div
          className="whitespace-pre-wrap rounded-lg border border-neutral-200 bg-neutral-50 p-4 text-sm leading-relaxed text-neutral-800"
          dangerouslySetInnerHTML={{ __html: digestText }}
        />
      )}

      <div className="divide-y divide-neutral-100">
        {run.results.map((item, idx) => (
          <div key={idx} className="min-w-0 py-3 first:pt-0 last:pb-0">
            <div className="flex items-start justify-between gap-3">
              <a
                href={item.url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex min-w-0 items-center gap-1.5 text-sm font-medium text-neutral-900 hover:underline"
              >
                <span className="break-words">
                  {idx + 1}. {item.title || item.url}
                </span>
                <ExternalLink className="h-3 w-3 shrink-0 text-neutral-400" />
              </a>
              <span className="shrink-0 rounded-md border border-neutral-200 bg-neutral-50 px-2 py-0.5 text-[11px] font-medium text-neutral-600">
                {item.source}
              </span>
            </div>
            {item.summary && (
              <p className="mt-1 whitespace-pre-wrap text-xs leading-relaxed text-neutral-500">
                {item.summary}
              </p>
            )}
          </div>
        ))}
      </div>
    </section>
  )
}

const PAGE_TITLES = {
  search: 'Search',
  scrape: 'Scrape URL',
  ask: 'Ask Saved',
  schedules: 'Schedules',
  watches: 'Watches',
  history: 'History',
  audit: 'Audit Logs',
}

export default function App() {
  const [overview, setOverview] = useState({
    last_run: null,
    history: [],
    schedules: [],
    watches: [],
    audit_logs: [],
  })
  const [nav, setNav] = useState('search')

  const [searchRun, setSearchRun] = useState(null)
  const [searchAnswer, setSearchAnswer] = useState('')
  const [searchDigest, setSearchDigest] = useState('')

  const [scrapeRun, setScrapeRun] = useState(null)
  const [scrapeSummary, setScrapeSummary] = useState('')
  const [scrapeDigest, setScrapeDigest] = useState('')

  const [keyword, setKeyword] = useState('')
  const [scrapeUrl, setScrapeUrl] = useState('')
  const [forceJs, setForceJs] = useState(false)
  const [schedKeyword, setSchedKeyword] = useState('')
  const [schedInterval, setSchedInterval] = useState('daily')
  const [watchUrl, setWatchUrl] = useState('')
  const [watchInterval, setWatchInterval] = useState(300)
  const [emailTo, setEmailTo] = useState('')
  const [askQuestion, setAskQuestion] = useState('')
  const [askScope, setAskScope] = useState('all')
  const [askHistory, setAskHistory] = useState([])

  const [loading, setLoading] = useState(false)
  const [notice, setNotice] = useState(null)

  const notify = (text, type = 'ok') => {
    setNotice({ text, type })
    setTimeout(() => setNotice(null), 5000)
  }

  const refreshAll = async () => {
    try {
      const ov = await apiFetch('/api/overview')
      setOverview(ov)
      if (!searchRun && ov.last_run?.kind === 'search') setSearchRun(ov.last_run)
      if (!scrapeRun && ov.last_run?.kind === 'scrape') setScrapeRun(ov.last_run)
    } catch (err) {
      notify(err.message, 'error')
    }
  }

  useEffect(() => {
    refreshAll()
  }, [])

  const runScrape = async (url, jsFlag = forceJs) => {
    setLoading(true)
    setScrapeSummary('')
    setScrapeDigest('')
    try {
      const data = await apiFetch('/api/scrape', {
        method: 'POST',
        body: JSON.stringify({ url, force_js: jsFlag }),
      })
      setScrapeRun(data.run)
      setScrapeSummary(data.summary || '')
      setNav('scrape')
      notify('Page scraped successfully')
      refreshAll()
    } catch (err) {
      notify(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  const handleSearch = async (e) => {
    e.preventDefault()
    const q = keyword.trim()
    if (!q) return
    if (/^https?:\/\/\S+$/i.test(q)) {
      setScrapeUrl(q)
      await runScrape(q, false)
      return
    }
    setLoading(true)
    setSearchDigest('')
    try {
      const data = await apiFetch('/api/search', {
        method: 'POST',
        body: JSON.stringify({ keyword: q }),
      })
      setSearchRun(data.run)
      setSearchAnswer(data.answer || '')
      notify(`Collected ${data.run.results.length} results for "${q}"`)
      refreshAll()
    } catch (err) {
      notify(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  const handleScrapeSubmit = async (e) => {
    e.preventDefault()
    if (!scrapeUrl.trim()) return
    await runScrape(scrapeUrl.trim(), forceJs)
  }

  const handleAsk = async (e) => {
    e.preventDefault()
    const q = askQuestion.trim()
    if (!q) return
    setLoading(true)
    try {
      const run_id = askScope === 'all' ? null : Number(askScope)
      const data = await apiFetch('/api/ask', {
        method: 'POST',
        body: JSON.stringify({ question: q, run_id }),
      })
      setAskHistory((prev) => [
        { question: q, answer: data.answer, sources: data.sources || [] },
        ...prev,
      ])
      setAskQuestion('')
      refreshAll()
    } catch (err) {
      notify(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  const handleSchedule = async (e) => {
    e.preventDefault()
    if (!schedKeyword.trim()) return
    setLoading(true)
    try {
      await apiFetch('/api/schedules', {
        method: 'POST',
        body: JSON.stringify({ keyword: schedKeyword, interval_type: schedInterval }),
      })
      setSchedKeyword('')
      notify('Schedule created')
      refreshAll()
    } catch (err) {
      notify(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  const handleWatch = async (e) => {
    e.preventDefault()
    if (!watchUrl.trim()) return
    setLoading(true)
    try {
      await apiFetch('/api/watches', {
        method: 'POST',
        body: JSON.stringify({ url: watchUrl, interval_seconds: Number(watchInterval) }),
      })
      setWatchUrl('')
      notify('Page watch started')
      refreshAll()
    } catch (err) {
      notify(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  const handleDigest = async (run, target) => {
    if (!run) return
    setLoading(true)
    try {
      const data = await apiFetch(`/api/digest/${run.id}`, { method: 'POST' })
      if (target === 'scrape') setScrapeDigest(data.digest)
      else setSearchDigest(data.digest)
    } catch (err) {
      notify(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  const handleEmail = async (run) => {
    if (!run) return
    setLoading(true)
    try {
      const data = await apiFetch('/api/email', {
        method: 'POST',
        body: JSON.stringify({ run_id: run.id, recipient: emailTo }),
      })
      notify(data.message)
      refreshAll()
    } catch (err) {
      notify(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  const handleClear = async () => {
    setLoading(true)
    try {
      const c = await apiFetch('/api/clear', { method: 'POST' })
      setSearchRun(null)
      setSearchAnswer('')
      setSearchDigest('')
      setScrapeRun(null)
      setScrapeSummary('')
      setScrapeDigest('')
      setAskHistory([])
      notify(`Cleared ${c.runs} runs, ${c.schedules} schedules, ${c.watches} watches`)
      refreshAll()
    } catch (err) {
      notify(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  const handleRestore = async () => {
    setLoading(true)
    try {
      const res = await apiFetch('/api/restore', { method: 'POST' })
      notify(res.message)
      refreshAll()
    } catch (err) {
      notify(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  const loadRun = async (id) => {
    try {
      const run = await apiFetch(`/api/runs/${id}`)
      if (run.kind === 'scrape') {
        setScrapeRun(run)
        setScrapeSummary('')
        setScrapeDigest('')
        setNav('scrape')
      } else {
        setSearchRun(run)
        setSearchAnswer('')
        setSearchDigest('')
        setNav('search')
      }
    } catch (err) {
      notify(err.message, 'error')
    }
  }

  const navGroups = [
    {
      heading: 'Collect',
      items: [
        { id: 'search', label: 'Search', icon: Search },
        { id: 'scrape', label: 'Scrape URL', icon: Globe },
        { id: 'ask', label: 'Ask Saved', icon: MessageSquare },
      ],
    },
    {
      heading: 'Automation',
      items: [
        { id: 'schedules', label: 'Schedules', icon: Clock, count: overview.schedules.length },
        { id: 'watches', label: 'Watches', icon: Eye, count: overview.watches.length },
      ],
    },
    {
      heading: 'Data',
      items: [
        { id: 'history', label: 'History', icon: History, count: overview.history.length },
        { id: 'audit', label: 'Audit Logs', icon: Activity, count: overview.audit_logs.length },
      ],
    },
  ]

  return (
    <div className="flex h-screen overflow-hidden bg-neutral-50 text-neutral-900">
      {/* Fixed Left Sidebar */}
      <aside className="hidden h-full w-60 shrink-0 flex-col justify-between overflow-y-auto border-r border-neutral-200 bg-white p-4 md:flex">
        <div className="space-y-6">
          <div className="flex items-center gap-2.5 px-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-neutral-950 text-white">
              <Sparkles className="h-4 w-4" />
            </div>
            <div>
              <p className="text-sm font-semibold tracking-tight text-neutral-950">
                Data Assistant
              </p>
              <p className="text-[11px] text-neutral-500">Admin Console</p>
            </div>
          </div>

          <nav className="space-y-5">
            {navGroups.map((group) => (
              <div key={group.heading} className="space-y-1">
                <p className="px-3 text-[11px] font-medium tracking-wide text-neutral-400 uppercase">
                  {group.heading}
                </p>
                {group.items.map(({ id, label, icon: Icon, count }) => (
                  <button
                    key={id}
                    onClick={() => setNav(id)}
                    className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm font-medium transition ${
                      nav === id
                        ? 'bg-neutral-950 text-white'
                        : 'text-neutral-600 hover:bg-neutral-100 hover:text-neutral-950'
                    }`}
                  >
                    <span className="inline-flex items-center gap-2.5">
                      <Icon className="h-4 w-4" />
                      {label}
                    </span>
                    {typeof count === 'number' && (
                      <span
                        className={`rounded-md px-1.5 py-0.5 text-[11px] ${
                          nav === id
                            ? 'bg-white/15 text-white'
                            : 'bg-neutral-100 text-neutral-600'
                        }`}
                      >
                        {count}
                      </span>
                    )}
                  </button>
                ))}
              </div>
            ))}
          </nav>
        </div>

        <div className="space-y-1 border-t border-neutral-200 pt-3">
          <button
            onClick={async () => {
              try {
                const r = await apiFetch('/api/linkgmail', { method: 'POST' })
                notify(r.message)
              } catch (err) {
                notify(err.message, 'error')
              }
            }}
            className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
          >
            <Mail className="h-3.5 w-3.5" /> Test Gmail
          </button>
          <button
            onClick={handleClear}
            className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
          >
            <Trash2 className="h-3.5 w-3.5" /> Clear Data
          </button>
          <button
            onClick={handleRestore}
            className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
          >
            <RotateCcw className="h-3.5 w-3.5" /> Restore Data
          </button>
        </div>
      </aside>

      {/* Main Column */}
      <div className="flex h-full min-w-0 flex-1 flex-col overflow-hidden">
        <header className="shrink-0 border-b border-neutral-200 bg-white/90 backdrop-blur">
          <div className="flex w-full flex-wrap items-center justify-between gap-3 px-6 py-3">
            <h1 className="text-sm font-semibold text-neutral-950">{PAGE_TITLES[nav]}</h1>

            <div className="flex items-center gap-2">
              <div className="flex flex-wrap gap-1 md:hidden">
                {Object.keys(PAGE_TITLES).map((id) => (
                  <button
                    key={id}
                    onClick={() => setNav(id)}
                    className={`rounded-md px-2 py-1 text-xs font-medium ${
                      nav === id
                        ? 'bg-neutral-950 text-white'
                        : 'bg-neutral-100 text-neutral-700'
                    }`}
                  >
                    {PAGE_TITLES[id]}
                  </button>
                ))}
              </div>
              <button
                onClick={refreshAll}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-neutral-200 bg-white px-3 py-1.5 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
              >
                <RefreshCw className="h-3.5 w-3.5" /> Refresh
              </button>
            </div>
          </div>
        </header>

        <main className="w-full min-w-0 flex-1 space-y-5 overflow-x-hidden overflow-y-auto px-6 py-6">
          {notice && (
            <div
              className={`rounded-lg border px-4 py-2.5 text-sm ${
                notice.type === 'error'
                  ? 'border-red-200 bg-red-50 text-red-800'
                  : 'border-neutral-200 bg-white text-neutral-900 shadow-xs'
              }`}
            >
              {notice.text}
            </div>
          )}

          {/* Search View */}
          {nav === 'search' && (
            <>
              <form
                onSubmit={handleSearch}
                className="flex flex-col gap-2.5 rounded-xl border border-neutral-200 bg-white p-4 sm:flex-row"
              >
                <input
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                  placeholder="Search Google News, Wikipedia, Hacker News..."
                  className="min-w-0 flex-1 rounded-lg border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm focus:border-neutral-950 focus:bg-white focus:outline-none"
                />
                <button
                  disabled={loading}
                  className="shrink-0 rounded-lg bg-neutral-950 px-5 py-2 text-sm font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
                >
                  {loading ? 'Searching...' : 'Search'}
                </button>
              </form>

              <RunResultsCard
                run={searchRun}
                answerText={searchAnswer}
                digestText={searchDigest}
                emailTo={emailTo}
                setEmailTo={setEmailTo}
                loading={loading}
                onDigest={() => handleDigest(searchRun, 'search')}
                onEmail={() => handleEmail(searchRun)}
              />
            </>
          )}

          {/* Scrape View */}
          {nav === 'scrape' && (
            <>
              <form
                onSubmit={handleScrapeSubmit}
                className="flex flex-col gap-2.5 rounded-xl border border-neutral-200 bg-white p-4 sm:flex-row sm:items-center"
              >
                <input
                  value={scrapeUrl}
                  onChange={(e) => setScrapeUrl(e.target.value)}
                  placeholder="https://example.com"
                  className="min-w-0 flex-1 rounded-lg border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm focus:border-neutral-950 focus:bg-white focus:outline-none"
                />
                <label className="inline-flex shrink-0 items-center gap-2 text-xs font-medium text-neutral-600">
                  <input
                    type="checkbox"
                    checked={forceJs}
                    onChange={(e) => setForceJs(e.target.checked)}
                    className="rounded border-neutral-300 text-neutral-950 focus:ring-neutral-950"
                  />
                  JS rendering
                </label>
                <button
                  disabled={loading}
                  className="shrink-0 rounded-lg bg-neutral-950 px-5 py-2 text-sm font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
                >
                  {loading ? 'Scraping...' : 'Scrape'}
                </button>
              </form>

              <RunResultsCard
                run={scrapeRun}
                answerText={scrapeSummary}
                digestText={scrapeDigest}
                emailTo={emailTo}
                setEmailTo={setEmailTo}
                loading={loading}
                onDigest={() => handleDigest(scrapeRun, 'scrape')}
                onEmail={() => handleEmail(scrapeRun)}
              />
            </>
          )}

          {/* Ask Saved View */}
          {nav === 'ask' && (
            <div className="space-y-4">
              <form
                onSubmit={handleAsk}
                className="flex flex-col gap-2.5 rounded-xl border border-neutral-200 bg-white p-4 sm:flex-row"
              >
                <input
                  value={askQuestion}
                  onChange={(e) => setAskQuestion(e.target.value)}
                  placeholder="Ask anything about pages you have scraped or searched..."
                  className="min-w-0 flex-1 rounded-lg border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm focus:border-neutral-950 focus:bg-white focus:outline-none"
                />
                <select
                  value={askScope}
                  onChange={(e) => setAskScope(e.target.value)}
                  className="max-w-xs shrink-0 rounded-lg border border-neutral-200 bg-neutral-50 px-3 py-2 text-sm text-neutral-800"
                >
                  <option value="all">All saved pages</option>
                  {overview.history.map((h) => (
                    <option key={h.id} value={String(h.id)}>
                      #{h.id} {h.query.slice(0, 32)}
                    </option>
                  ))}
                </select>
                <button
                  disabled={loading}
                  className="shrink-0 rounded-lg bg-neutral-950 px-5 py-2 text-sm font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
                >
                  {loading ? 'Thinking...' : 'Ask'}
                </button>
              </form>

              {askHistory.length === 0 ? (
                <div className="rounded-xl border border-neutral-200 bg-white px-6 py-12 text-center text-sm text-neutral-400">
                  Ask a question above to search across all your saved pages and get a grounded answer.
                </div>
              ) : (
                <div className="space-y-3">
                  {askHistory.map((item, idx) => (
                    <div
                      key={idx}
                      className="space-y-2 rounded-xl border border-neutral-200 bg-white p-5 text-sm"
                    >
                      <p className="font-semibold text-neutral-950">Q: {item.question}</p>
                      <p className="whitespace-pre-wrap leading-relaxed text-neutral-700">
                        {item.answer}
                      </p>
                      {item.sources.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1.5 border-t border-neutral-100 pt-3">
                          <span className="text-xs font-medium text-neutral-500">Sources:</span>
                          {item.sources.map((s) => (
                            <button
                              key={s.run_id}
                              type="button"
                              onClick={() => loadRun(s.run_id)}
                              className="rounded-md border border-neutral-200 bg-neutral-50 px-2 py-0.5 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
                            >
                              #{s.run_id} {s.title.slice(0, 40)}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Schedules View */}
          {nav === 'schedules' && (
            <div className="space-y-4">
              <form
                onSubmit={handleSchedule}
                className="flex flex-col gap-2.5 rounded-xl border border-neutral-200 bg-white p-4 sm:flex-row"
              >
                <input
                  value={schedKeyword}
                  onChange={(e) => setSchedKeyword(e.target.value)}
                  placeholder="Keyword to monitor automatically..."
                  className="min-w-0 flex-1 rounded-lg border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm focus:border-neutral-950 focus:bg-white focus:outline-none"
                />
                <select
                  value={schedInterval}
                  onChange={(e) => setSchedInterval(e.target.value)}
                  className="shrink-0 rounded-lg border border-neutral-200 bg-neutral-50 px-3 py-2 text-sm text-neutral-800"
                >
                  <option value="daily">Daily</option>
                  <option value="weekly">Weekly</option>
                  <option value="test">Test (60s)</option>
                </select>
                <button
                  disabled={loading}
                  className="shrink-0 rounded-lg bg-neutral-950 px-5 py-2 text-sm font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
                >
                  Add Schedule
                </button>
              </form>

              <section className="rounded-xl border border-neutral-200 bg-white p-5">
                {overview.schedules.length === 0 ? (
                  <p className="py-6 text-center text-sm text-neutral-400">No active schedules.</p>
                ) : (
                  <div className="divide-y divide-neutral-100">
                    {overview.schedules.map((s) => (
                      <div key={s.id} className="flex items-center justify-between gap-3 py-3 text-sm">
                        <span className="min-w-0 truncate">
                          <span className="font-medium text-neutral-950">#{s.id} {s.keyword}</span>{' '}
                          <span className="text-xs text-neutral-500">({s.interval_type})</span>
                        </span>
                        <button
                          onClick={async () => {
                            await apiFetch(`/api/schedules/${s.id}`, { method: 'DELETE' })
                            refreshAll()
                          }}
                          className="shrink-0 rounded-md border border-neutral-200 px-2.5 py-1 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
                        >
                          Stop
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>
          )}

          {/* Watches View */}
          {nav === 'watches' && (
            <div className="space-y-4">
              <form
                onSubmit={handleWatch}
                className="flex flex-col gap-2.5 rounded-xl border border-neutral-200 bg-white p-4 sm:flex-row"
              >
                <input
                  value={watchUrl}
                  onChange={(e) => setWatchUrl(e.target.value)}
                  placeholder="https://example.com"
                  className="min-w-0 flex-1 rounded-lg border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm focus:border-neutral-950 focus:bg-white focus:outline-none"
                />
                <input
                  type="number"
                  min="30"
                  value={watchInterval}
                  onChange={(e) => setWatchInterval(e.target.value)}
                  className="w-28 shrink-0 rounded-lg border border-neutral-200 bg-neutral-50 px-3 py-2 text-sm"
                />
                <button
                  disabled={loading}
                  className="shrink-0 rounded-lg bg-neutral-950 px-5 py-2 text-sm font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
                >
                  Start Watch
                </button>
              </form>

              <section className="rounded-xl border border-neutral-200 bg-white p-5">
                {overview.watches.length === 0 ? (
                  <p className="py-6 text-center text-sm text-neutral-400">No active watches.</p>
                ) : (
                  <div className="divide-y divide-neutral-100">
                    {overview.watches.map((w) => (
                      <div key={w.id} className="flex items-center justify-between gap-3 py-3 text-sm">
                        <span className="min-w-0 truncate">
                          <span className="font-medium text-neutral-950">#{w.id}</span> {w.url}{' '}
                          <span className="text-xs text-neutral-500">({w.interval_seconds}s)</span>
                        </span>
                        <button
                          onClick={async () => {
                            await apiFetch(`/api/watches/${w.id}`, { method: 'DELETE' })
                            refreshAll()
                          }}
                          className="shrink-0 rounded-md border border-neutral-200 px-2.5 py-1 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
                        >
                          Stop
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>
          )}

          {/* History View */}
          {nav === 'history' && (
            <section className="rounded-xl border border-neutral-200 bg-white p-5">
              {overview.history.length === 0 ? (
                <p className="py-8 text-center text-sm text-neutral-400">No history yet.</p>
              ) : (
                <div className="divide-y divide-neutral-100">
                  {overview.history.map((h) => (
                    <button
                      key={h.id}
                      onClick={() => loadRun(h.id)}
                      className="flex w-full items-center justify-between py-3 text-left hover:bg-neutral-50"
                    >
                      <div className="min-w-0 flex-1 pr-3">
                        <p className="truncate text-sm font-medium text-neutral-900">
                          #{h.id} {h.query}
                        </p>
                        <p className="text-xs text-neutral-500">
                          {h.kind} • {h.created_at}
                        </p>
                      </div>
                      <span className="shrink-0 rounded-md bg-neutral-100 px-2 py-0.5 text-xs font-medium text-neutral-700">
                        {h.count} items
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </section>
          )}

          {/* Audit Logs View */}
          {nav === 'audit' && (
            <section className="rounded-xl border border-neutral-200 bg-white p-5">
              {overview.audit_logs.length === 0 ? (
                <p className="py-8 text-center text-sm text-neutral-400">No audit logs yet.</p>
              ) : (
                <div className="divide-y divide-neutral-100">
                  {overview.audit_logs.map((log) => (
                    <div key={log.id} className="flex items-center justify-between gap-4 py-2.5 text-xs">
                      <div className="min-w-0">
                        <span className="font-semibold text-neutral-900">{log.action}</span>
                        <p className="truncate text-neutral-500">{log.detail}</p>
                      </div>
                      <span
                        className={`shrink-0 rounded-md px-2 py-0.5 font-medium ${
                          log.status === 'ok'
                            ? 'bg-neutral-100 text-neutral-800'
                            : 'bg-red-50 text-red-700'
                        }`}
                      >
                        {log.status} • {log.duration_ms}ms
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}
        </main>
      </div>
    </div>
  )
}
