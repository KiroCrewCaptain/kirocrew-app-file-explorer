/**
 * A search the person repeats after the files changed must read the folder
 * again. The app's QueryClient holds a read fresh forever unless the read sets
 * its own `staleTime` (the tree's nodes and the path bar's suggestions do), so
 * the same text typed into a reopened search panel replayed the old hits.
 */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

vi.mock('../src/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../src/api')>()),
  fileExplorerApi: { search: vi.fn() },
}))

import { fileExplorerApi } from '../src/api'
import SearchPanel from '../src/SearchPanel'

const hit = (preview: string, line: number) => ({
  results: [{ file: '/srv/u/src/main.ts', line, col: 1, preview }],
  engine: 'rg',
  truncated: false,
})

// The app's own client: fresh forever, kept 30 minutes after its last reader.
function hostClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity, gcTime: 30 * 60_000 } },
  })
}

function panel(qc: QueryClient) {
  return (
    <QueryClientProvider client={qc}>
      <SearchPanel rootPath="/srv/u" onClose={vi.fn()} onJump={vi.fn()} />
    </QueryClientProvider>
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.useFakeTimers({ toFake: ['Date'], now: Date.now() })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('SearchPanel repeated search', () => {
  it('reads again when the same text is searched after the files changed', async () => {
    const qc = hostClient()
    vi.mocked(fileExplorerApi.search).mockResolvedValue(hit('// TODO: rename foo', 12))

    const first = render(panel(qc))
    await userEvent.type(screen.getByPlaceholderText(/Search in/), 'TODO')
    await waitFor(() => expect(screen.getByText('// TODO: rename foo')).toBeInTheDocument())
    // The person clicks the hit, fixes it and the panel closes (as onJump does).
    first.unmount()
    // A minute later, the clock only (the debounce keeps its real timers).
    vi.setSystemTime(Date.now() + 60_000)

    vi.mocked(fileExplorerApi.search).mockResolvedValue(hit('// TODO: add tests', 40))
    render(panel(qc))
    await userEvent.type(screen.getByPlaceholderText(/Search in/), 'TODO')
    await waitFor(() => expect(screen.getByText('// TODO: add tests')).toBeInTheDocument())
    expect(screen.queryByText('// TODO: rename foo')).not.toBeInTheDocument()
  })

  it('serves a repeat inside the window from the cache, with no second request', async () => {
    const qc = hostClient()
    vi.mocked(fileExplorerApi.search).mockResolvedValue(hit('// TODO: rename foo', 12))
    const first = render(panel(qc))
    await userEvent.type(screen.getByPlaceholderText(/Search in/), 'TODO')
    await waitFor(() => expect(screen.getByText('// TODO: rename foo')).toBeInTheDocument())
    first.unmount()
    vi.setSystemTime(Date.now() + 2_000)
    render(panel(qc))
    await userEvent.type(screen.getByPlaceholderText(/Search in/), 'TODO')
    await waitFor(() => expect(screen.getByText('// TODO: rename foo')).toBeInTheDocument())
    expect(fileExplorerApi.search).toHaveBeenCalledTimes(1)
  })

  it('searches a new text once, with the root, the text and the glob', async () => {
    const qc = hostClient()
    vi.mocked(fileExplorerApi.search).mockResolvedValue(hit('const needle = 1', 3))
    render(panel(qc))
    await userEvent.type(screen.getByPlaceholderText(/Search in/), 'needle')
    await waitFor(() => expect(screen.getByText('const needle = 1')).toBeInTheDocument())
    expect(fileExplorerApi.search).toHaveBeenCalledTimes(1)
    expect(fileExplorerApi.search).toHaveBeenCalledWith('/srv/u', 'needle', '')
  })
})
