import { useEffect, useState } from 'react'
import {
  Activity,
  Bell,
  CalendarClock,
  Download,
  ExternalLink,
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

function formatDate(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

const ACTION_LABELS = {
  search: 'Telegram Search',
  web_search: 'Web Search',
  scrape: 'Telegram Website Read',
  web_scrape: 'Website Read',
  ask: 'Telegram Question',
  web_ask: 'Question Asked',
  login_session: 'Website Login Saved',
  intent_router: 'Smart Message Check',
  clear: 'Data Cleared',
  web_clear: 'Data Cleared',
  restore: 'Data Restored',
  web_restore: 'Data Restored',
  web_email: 'Email Sent',
  web_schedule: 'Auto Search Added',
  web_watch: 'Page Alert Added',
}

function formatAction(action) {
  return ACTION_LABELS[action] || action.replace(/_/g, ' ')
}

function formatDuration(ms) {
  if (!ms || ms < 1000) return `${ms || 0} ms`
  return `${(ms / 1000).toFixed(1)}s`
}

const PAGE_META = {
  search: {
    title: 'Search the Web',
    subtitle: 'Search Google News, Wikipedia, and Hacker News to get a quick answer and links.',
  },
  scrape: {
    title: 'Read a Website',
    subtitle: 'Paste any webpage link to extract its summary and important links.',
  },
  ask: {
    title: 'Ask My Saved Pages',
    subtitle: 'Ask a question and get an answer only from pages you previously saved.',
  },
  schedules: {
    title: 'Auto Searches',
    subtitle: 'Repeat a search automatically every day or week and receive it on Telegram.',
  },
  watches: {
    title: 'Page Alerts',
    subtitle: 'Get a Telegram message whenever a website you are watching changes.',
  },
  history: {
    title: 'Past Activity',
    subtitle: 'Click any item below to open its full results again.',
  },
  audit: {
    title: 'System Log',
    subtitle: 'A simple timeline of actions performed by the bot and dashboard.',
  },
}

function ResultsView({
  run,
  summaryHtml,
  digestHtml,
  emailTo,
  setEmailTo,
  loading,
  onDigest,
  onEmail,
}) {
  if (!run) {
    return (
      <div className="rounded-xl border border-dashed border-neutral-300 bg-white px-6 py-14 text-center">
        <p className="text-sm font-medium text-neutral-700">Nothing here yet</p>
        <p className="mt-1 text-xs text-neutral-500">
          Use the bar above to run your first task, or open an older result from Past Activity.
        </p>
      </div>
    )
  }

  const isScrape = run.kind === 'scrape'
  const mainItem = isScrape ? run.results[0] : null
  const linkItems = isScrape ? run.results.slice(1) : run.results

  return (
    <section className="min-w-0 space-y-5 overflow-hidden rounded-xl border border-neutral-200 bg-white p-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-neutral-100 pb-4">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="rounded-md bg-neutral-100 px-2 py-0.5 text-[11px] font-medium text-neutral-600">
              {isScrape ? 'Website' : 'Search'} #{run.id}
            </span>
            <span className="text-xs text-neutral-400">{formatDate(run.created_at)}</span>
          </div>
          <h2 className="mt-1.5 break-all text-base font-semibold text-neutral-950">
            {mainItem?.title || run.query}
          </h2>
          {isScrape && (
            <a
              href={run.query}
              target="_blank"
              rel="noreferrer"
              className="mt-0.5 inline-flex max-w-full items-center gap-1 break-all text-xs text-neutral-500 hover:text-neutral-900 hover:underline"
            >
              {run.query}
              <ExternalLink className="h-3 w-3 shrink-0" />
            </a>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <a
            href={`${API_BASE}/api/export/${run.id}?fmt=csv`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-neutral-200 bg-white px-3 py-1.5 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
          >
            <Download className="h-3.5 w-3.5" /> Save CSV
          </a>
          <a
            href={`${API_BASE}/api/export/${run.id}?fmt=xlsx`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-neutral-200 bg-white px-3 py-1.5 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
          >
            <Download className="h-3.5 w-3.5" /> Save Excel
          </a>
          <button
            onClick={onDigest}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-neutral-200 bg-white px-3 py-1.5 text-xs font-medium text-neutral-700 hover:bg-neutral-100 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" /> Summarize
          </button>
        </div>
      </div>

      {/* Summary / Answer Box */}
      {(summaryHtml || (isScrape && mainItem?.summary)) && (
        <div className="rounded-lg border border-neutral-200 bg-neutral-50 p-4">
          <p className="mb-1.5 text-xs font-semibold tracking-wide text-neutral-500 uppercase">
            {isScrape ? 'Page Summary' : 'Quick Answer'}
          </p>
          {summaryHtml ? (
            <div
              className="whitespace-pre-wrap text-sm leading-relaxed text-neutral-800"
              dangerouslySetInnerHTML={{ __html: summaryHtml }}
            />
          ) : (
            <p className="whitespace-pre-wrap text-sm leading-relaxed text-neutral-800">
              {mainItem.summary}
            </p>
          )}
        </div>
      )}

      {digestHtml && (
        <div className="rounded-lg border border-neutral-200 bg-neutral-50 p-4">
          <p className="mb-1.5 text-xs font-semibold tracking-wide text-neutral-500 uppercase">
            Short Digest
          </p>
          <div
            className="whitespace-pre-wrap text-sm leading-relaxed text-neutral-800"
            dangerouslySetInnerHTML={{ __html: digestHtml }}
          />
        </div>
      )}

      {/* Email Bar */}
      <div className="flex flex-col gap-2 rounded-lg border border-neutral-100 bg-neutral-50/70 p-3 sm:flex-row sm:items-center">
        <input
          value={emailTo}
          onChange={(e) => setEmailTo(e.target.value)}
          placeholder="Enter email address (leave blank to send to your default Gmail)"
          className="min-w-0 flex-1 rounded-lg border border-neutral-200 bg-white px-3 py-1.5 text-xs focus:border-neutral-950 focus:outline-none"
        />
        <button
          onClick={onEmail}
          disabled={loading}
          className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg bg-neutral-950 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
        >
          <Mail className="h-3.5 w-3.5" /> Send by Email
        </button>
      </div>

      {/* Links List */}
      {linkItems.length > 0 && (
        <div>
          <p className="mb-3 text-xs font-semibold tracking-wide text-neutral-500 uppercase">
            {isScrape ? `Links found on page (${linkItems.length})` : `Sources found (${linkItems.length})`}
          </p>
          <div className="divide-y divide-neutral-100 rounded-lg border border-neutral-200">
            {linkItems.map((item, idx) => (
              <div key={idx} className="min-w-0 px-4 py-3 hover:bg-neutral-50">
                <div className="flex items-start justify-between gap-3">
                  <a
                    href={item.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex min-w-0 items-center gap-1.5 text-sm font-medium text-neutral-900 hover:underline"
                  >
                    <span className="break-words">{item.title || item.url}</span>
                    <ExternalLink className="h-3 w-3 shrink-0 text-neutral-400" />
                  </a>
                  <span className="shrink-0 rounded-md bg-neutral-100 px-2 py-0.5 text-[11px] font-medium text-neutral-600">
                    {item.source === 'Page Link' ? 'Link' : item.source}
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
        </div>
      )}
    </section>
  )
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
      notify('Website read successfully')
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
      notify(`Found ${data.run.results.length} results for "${q}"`)
      refreshAll()
    } catch (err) {
      notify(err.message, 'error')
    } finally {
      setLoading(false)
    }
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
      notify('Auto search added')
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
      notify('Page alert started')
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
      notify(`Cleared ${c.runs} items, ${c.schedules} auto searches, ${c.watches} alerts`)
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
      heading: 'Find & Read',
      items: [
        { id: 'search', label: 'Search Web', icon: Search },
        { id: 'scrape', label: 'Read a Website', icon: Globe },
        { id: 'ask', label: 'Ask Saved Pages', icon: MessageSquare },
      ],
    },
    {
      heading: 'Automations',
      items: [
        { id: 'schedules', label: 'Auto Searches', icon: CalendarClock, count: overview.schedules.length },
        { id: 'watches', label: 'Page Alerts', icon: Bell, count: overview.watches.length },
      ],
    },
    {
      heading: 'Records',
      items: [
        { id: 'history', label: 'Past Activity', icon: History, count: overview.history.length },
        { id: 'audit', label: 'System Log', icon: Activity, count: overview.audit_logs.length },
      ],
    },
  ]

  const meta = PAGE_META[nav]

  return (
    <div className="flex h-screen overflow-hidden bg-neutral-50 text-neutral-900">
      {/* Fixed Sidebar */}
      <aside className="hidden h-full w-64 shrink-0 flex-col justify-between overflow-y-auto border-r border-neutral-200 bg-white p-4 md:flex">
        <div className="space-y-6">
          <div className="flex items-center gap-2.5 px-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-neutral-950 text-white">
              <Sparkles className="h-4 w-4" />
            </div>
            <div>
              <p className="text-sm font-semibold tracking-tight text-neutral-950">
                Data Assistant
              </p>
              <p className="text-[11px] text-neutral-500">Simple Control Panel</p>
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
          <p className="px-3 pb-1 text-[11px] font-medium tracking-wide text-neutral-400 uppercase">
            Quick Tools
          </p>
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
            <Mail className="h-3.5 w-3.5" /> Check Gmail Link
          </button>
          <button
            onClick={handleClear}
            className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
          >
            <Trash2 className="h-3.5 w-3.5" /> Clear Saved Data
          </button>
          <button
            onClick={handleRestore}
            className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
          >
            <RotateCcw className="h-3.5 w-3.5" /> Restore Cleared Data
          </button>
        </div>
      </aside>

      {/* Main Column */}
      <div className="flex h-full min-w-0 flex-1 flex-col overflow-hidden">
        <header className="shrink-0 border-b border-neutral-200 bg-white">
          <div className="flex w-full flex-wrap items-center justify-between gap-3 px-6 py-4">
            <div>
              <h1 className="text-base font-semibold text-neutral-950">{meta.title}</h1>
              <p className="text-xs text-neutral-500">{meta.subtitle}</p>
            </div>

            <div className="flex items-center gap-2">
              <div className="flex flex-wrap gap-1 md:hidden">
                {Object.keys(PAGE_META).map((id) => (
                  <button
                    key={id}
                    onClick={() => setNav(id)}
                    className={`rounded-md px-2 py-1 text-xs font-medium ${
                      nav === id
                        ? 'bg-neutral-950 text-white'
                        : 'bg-neutral-100 text-neutral-700'
                    }`}
                  >
                    {PAGE_META[id].title}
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

          {nav === 'search' && (
            <>
              <form
                onSubmit={handleSearch}
                className="flex flex-col gap-2.5 rounded-xl border border-neutral-200 bg-white p-4 sm:flex-row"
              >
                <input
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                  placeholder="Type a topic (example: latest AI news)..."
                  className="min-w-0 flex-1 rounded-lg border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm focus:border-neutral-950 focus:bg-white focus:outline-none"
                />
                <button
                  disabled={loading}
                  className="shrink-0 rounded-lg bg-neutral-950 px-5 py-2 text-sm font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
                >
                  {loading ? 'Searching...' : 'Search'}
                </button>
              </form>

              <ResultsView
                run={searchRun}
                summaryHtml={searchAnswer}
                digestHtml={searchDigest}
                emailTo={emailTo}
                setEmailTo={setEmailTo}
                loading={loading}
                onDigest={() => handleDigest(searchRun, 'search')}
                onEmail={() => handleEmail(searchRun)}
              />
            </>
          )}

          {nav === 'scrape' && (
            <>
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  if (scrapeUrl.trim()) runScrape(scrapeUrl.trim(), forceJs)
                }}
                className="flex flex-col gap-2.5 rounded-xl border border-neutral-200 bg-white p-4 sm:flex-row sm:items-center"
              >
                <input
                  value={scrapeUrl}
                  onChange={(e) => setScrapeUrl(e.target.value)}
                  placeholder="Paste website link (example: https://example.com)"
                  className="min-w-0 flex-1 rounded-lg border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm focus:border-neutral-950 focus:bg-white focus:outline-none"
                />
                <label className="inline-flex shrink-0 items-center gap-2 text-xs font-medium text-neutral-600">
                  <input
                    type="checkbox"
                    checked={forceJs}
                    onChange={(e) => setForceJs(e.target.checked)}
                    className="rounded border-neutral-300 text-neutral-950 focus:ring-neutral-950"
                  />
                  Interactive page
                </label>
                <button
                  disabled={loading}
                  className="shrink-0 rounded-lg bg-neutral-950 px-5 py-2 text-sm font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
                >
                  {loading ? 'Reading...' : 'Read Page'}
                </button>
              </form>

              <ResultsView
                run={scrapeRun}
                summaryHtml={scrapeSummary}
                digestHtml={scrapeDigest}
                emailTo={emailTo}
                setEmailTo={setEmailTo}
                loading={loading}
                onDigest={() => handleDigest(scrapeRun, 'scrape')}
                onEmail={() => handleEmail(scrapeRun)}
              />
            </>
          )}

          {nav === 'ask' && (
            <div className="space-y-4">
              <form
                onSubmit={handleAsk}
                className="flex flex-col gap-2.5 rounded-xl border border-neutral-200 bg-white p-4 sm:flex-row"
              >
                <input
                  value={askQuestion}
                  onChange={(e) => setAskQuestion(e.target.value)}
                  placeholder="Ask a question about pages you already saved..."
                  className="min-w-0 flex-1 rounded-lg border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm focus:border-neutral-950 focus:bg-white focus:outline-none"
                />
                <select
                  value={askScope}
                  onChange={(e) => setAskScope(e.target.value)}
                  className="max-w-xs shrink-0 rounded-lg border border-neutral-200 bg-neutral-50 px-3 py-2 text-sm text-neutral-800"
                >
                  <option value="all">Look in all saved pages</option>
                  {overview.history.map((h) => (
                    <option key={h.id} value={String(h.id)}>
                      Only #{h.id}: {h.query.slice(0, 30)}
                    </option>
                  ))}
                </select>
                <button
                  disabled={loading}
                  className="shrink-0 rounded-lg bg-neutral-950 px-5 py-2 text-sm font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
                >
                  {loading ? 'Checking...' : 'Ask'}
                </button>
              </form>

              {askHistory.length === 0 ? (
                <div className="rounded-xl border border-dashed border-neutral-300 bg-white px-6 py-14 text-center">
                  <p className="text-sm font-medium text-neutral-700">No questions asked yet</p>
                  <p className="mt-1 text-xs text-neutral-500">
                    Answers are strictly based on your saved searches and websites—no guessing.
                  </p>
                </div>
              ) : (
                <div className="space-y-3">
                  {askHistory.map((item, idx) => (
                    <div
                      key={idx}
                      className="space-y-2 rounded-xl border border-neutral-200 bg-white p-5 text-sm"
                    >
                      <p className="font-semibold text-neutral-950">{item.question}</p>
                      <p className="whitespace-pre-wrap leading-relaxed text-neutral-700">
                        {item.answer}
                      </p>
                      {item.sources.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1.5 border-t border-neutral-100 pt-3">
                          <span className="text-xs font-medium text-neutral-500">Answer from:</span>
                          {item.sources.map((s) => (
                            <button
                              key={s.run_id}
                              type="button"
                              onClick={() => loadRun(s.run_id)}
                              className="rounded-md border border-neutral-200 bg-neutral-50 px-2 py-0.5 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
                            >
                              #{s.run_id} {s.title.slice(0, 36)}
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

          {nav === 'schedules' && (
            <div className="space-y-4">
              <form
                onSubmit={handleSchedule}
                className="flex flex-col gap-2.5 rounded-xl border border-neutral-200 bg-white p-4 sm:flex-row"
              >
                <input
                  value={schedKeyword}
                  onChange={(e) => setSchedKeyword(e.target.value)}
                  placeholder="Topic to search automatically..."
                  className="min-w-0 flex-1 rounded-lg border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm focus:border-neutral-950 focus:bg-white focus:outline-none"
                />
                <select
                  value={schedInterval}
                  onChange={(e) => setSchedInterval(e.target.value)}
                  className="shrink-0 rounded-lg border border-neutral-200 bg-neutral-50 px-3 py-2 text-sm text-neutral-800"
                >
                  <option value="daily">Every day</option>
                  <option value="weekly">Every week</option>
                  <option value="test">Every 1 minute (test)</option>
                </select>
                <button
                  disabled={loading}
                  className="shrink-0 rounded-lg bg-neutral-950 px-5 py-2 text-sm font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
                >
                  Turn On
                </button>
              </form>

              <section className="rounded-xl border border-neutral-200 bg-white p-5">
                {overview.schedules.length === 0 ? (
                  <p className="py-8 text-center text-sm text-neutral-400">
                    No auto searches are running. Add one above to get updates on Telegram.
                  </p>
                ) : (
                  <div className="divide-y divide-neutral-100">
                    {overview.schedules.map((s) => (
                      <div key={s.id} className="flex items-center justify-between gap-3 py-3 text-sm">
                        <div className="min-w-0">
                          <p className="truncate font-medium text-neutral-950">{s.keyword}</p>
                          <p className="text-xs text-neutral-500">
                            Runs {s.interval_type === 'test' ? 'every 1 minute' : s.interval_type}
                          </p>
                        </div>
                        <button
                          onClick={async () => {
                            await apiFetch(`/api/schedules/${s.id}`, { method: 'DELETE' })
                            refreshAll()
                          }}
                          className="shrink-0 rounded-md border border-neutral-200 px-3 py-1 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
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

          {nav === 'watches' && (
            <div className="space-y-4">
              <form
                onSubmit={handleWatch}
                className="flex flex-col gap-2.5 rounded-xl border border-neutral-200 bg-white p-4 sm:flex-row"
              >
                <input
                  value={watchUrl}
                  onChange={(e) => setWatchUrl(e.target.value)}
                  placeholder="Website link to watch (example: https://example.com)"
                  className="min-w-0 flex-1 rounded-lg border border-neutral-200 bg-neutral-50 px-3.5 py-2 text-sm focus:border-neutral-950 focus:bg-white focus:outline-none"
                />
                <input
                  type="number"
                  min="30"
                  value={watchInterval}
                  onChange={(e) => setWatchInterval(e.target.value)}
                  title="Check interval in seconds"
                  className="w-28 shrink-0 rounded-lg border border-neutral-200 bg-neutral-50 px-3 py-2 text-sm"
                />
                <button
                  disabled={loading}
                  className="shrink-0 rounded-lg bg-neutral-950 px-5 py-2 text-sm font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
                >
                  Start Alert
                </button>
              </form>

              <section className="rounded-xl border border-neutral-200 bg-white p-5">
                {overview.watches.length === 0 ? (
                  <p className="py-8 text-center text-sm text-neutral-400">
                    No page alerts are active. Paste a link above to be notified when it changes.
                  </p>
                ) : (
                  <div className="divide-y divide-neutral-100">
                    {overview.watches.map((w) => (
                      <div key={w.id} className="flex items-center justify-between gap-3 py-3 text-sm">
                        <div className="min-w-0">
                          <p className="truncate font-medium text-neutral-950">{w.url}</p>
                          <p className="text-xs text-neutral-500">
                            Checks every {w.interval_seconds} seconds
                          </p>
                        </div>
                        <button
                          onClick={async () => {
                            await apiFetch(`/api/watches/${w.id}`, { method: 'DELETE' })
                            refreshAll()
                          }}
                          className="shrink-0 rounded-md border border-neutral-200 px-3 py-1 text-xs font-medium text-neutral-700 hover:bg-neutral-100"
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

          {nav === 'history' && (
            <section className="rounded-xl border border-neutral-200 bg-white">
              {overview.history.length === 0 ? (
                <p className="px-6 py-14 text-center text-sm text-neutral-400">
                  No past activity yet. Search the web or read a website to get started.
                </p>
              ) : (
                <div className="divide-y divide-neutral-100">
                  {overview.history.map((h) => (
                    <button
                      key={h.id}
                      onClick={() => loadRun(h.id)}
                      className="flex w-full items-center justify-between gap-4 px-5 py-3.5 text-left hover:bg-neutral-50"
                    >
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium text-neutral-900">
                          {h.query}
                        </p>
                        <p className="mt-0.5 text-xs text-neutral-500">
                          {h.kind === 'scrape' ? 'Website read' : 'Web search'} • {formatDate(h.created_at)}
                        </p>
                      </div>
                      <span className="shrink-0 rounded-md bg-neutral-100 px-2.5 py-1 text-xs font-medium text-neutral-700">
                        Open →
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </section>
          )}

          {nav === 'audit' && (
            <section className="rounded-xl border border-neutral-200 bg-white">
              {overview.audit_logs.length === 0 ? (
                <p className="px-6 py-14 text-center text-sm text-neutral-400">
                  No system events recorded yet.
                </p>
              ) : (
                <div className="divide-y divide-neutral-100">
                  {overview.audit_logs.map((log) => (
                    <div key={log.id} className="flex items-center justify-between gap-4 px-5 py-3">
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-neutral-900">
                          {formatAction(log.action)}
                        </p>
                        <p className="truncate text-xs text-neutral-500">
                          {log.detail}
                        </p>
                      </div>
                      <div className="shrink-0 text-right">
                        <span
                          className={`inline-block rounded-md px-2 py-0.5 text-[11px] font-medium ${
                            log.status === 'ok'
                              ? 'bg-neutral-100 text-neutral-800'
                              : 'bg-red-50 text-red-700'
                          }`}
                        >
                          {log.status === 'ok' ? 'Done' : 'Error'}
                        </span>
                        <p className="mt-0.5 text-[11px] text-neutral-400">
                          {formatDuration(log.duration_ms)} • {formatDate(log.created_at)}
                        </p>
                      </div>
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
