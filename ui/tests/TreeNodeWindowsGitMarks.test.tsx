/**
 * A Windows gateway prints every path with backslashes (`str(Path)` in
 * `backend/server.py`) while `git status --porcelain -z` keys are repo-relative
 * with `/`. The tree must still land each mark on its row.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

vi.mock('../src/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../src/api')>()),
  fileExplorerApi: {
    health: vi.fn(), tree: vi.fn(), read: vi.fn(), search: vi.fn(),
    gitStatus: vi.fn(), resolve: vi.fn(), complete: vi.fn(),
  },
}))

import { fileExplorerApi } from '../src/api'
import { STORAGE_KEY } from '../src/constants'
import FileExplorerPage from '../src/FileExplorerPage'
import TreeNode from '../src/TreeNode'
import type { TreeEntry, GitInfo } from '../src/types'

function renderNode(node: TreeEntry, gitMap: Map<string, GitInfo>, expanded: Record<string, boolean> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <TreeNode node={node} depth={0} expanded={expanded} toggleExpand={() => {}} selectedPath="" onSelect={() => {}} gitMap={gitMap} />
    </QueryClientProvider>,
  )
}

const ROOT = 'C:\\work\\project'
const gitMap = new Map<string, GitInfo>([
  [ROOT, { repoRoot: ROOT, branch: 'main', statuses: { 'app.py': 'M', 'src/lib/util.py': '??' } }],
])

describe('TreeNode git marks on a Windows gateway path', () => {
  it('marks a file directly under the repo root', () => {
    renderNode({ name: 'app.py', path: `${ROOT}\\app.py`, type: 'file' }, gitMap)
    expect(screen.getByTitle('git: M')).toBeInTheDocument()
  })

  it('marks a file in a subfolder from its slash-separated status key', () => {
    renderNode({ name: 'util.py', path: `${ROOT}\\src\\lib\\util.py`, type: 'file' }, gitMap)
    expect(screen.getByTitle('git: ??')).toBeInTheDocument()
  })

  it('marks a folder that holds a changed file', () => {
    renderNode({ name: 'src', path: `${ROOT}\\src`, type: 'dir', children: [] }, gitMap)
    expect(screen.getByTitle('git: M')).toBeInTheDocument()
  })

  it('marks the repo root folder itself when anything in it changed', () => {
    renderNode({ name: 'project', path: ROOT, type: 'dir', children: [] }, gitMap)
    expect(screen.getByTitle('git: M')).toBeInTheDocument()
  })

  it('marks a file whose drive and folder case differ from the repo root', () => {
    renderNode({ name: 'app.py', path: 'c:\\WORK\\project\\app.py', type: 'file' }, gitMap)
    expect(screen.getByTitle('git: M')).toBeInTheDocument()
  })

  it('marks a file inside a new untracked folder git folds to one entry', () => {
    const m = new Map<string, GitInfo>([[ROOT, { repoRoot: ROOT, branch: 'main', statuses: { 'notes/': '??' } }]])
    renderNode({ name: 'a.md', path: `${ROOT}\\notes\\deep\\a.md`, type: 'file' }, m)
    expect(screen.getByTitle('git: ??')).toBeInTheDocument()
  })

  it('marks a file on a UNC share repo', () => {
    const unc = '\\\\srv\\share\\repo'
    const m = new Map<string, GitInfo>([[unc, { repoRoot: unc, branch: 'main', statuses: { 'a/b.py': 'A' } }]])
    renderNode({ name: 'b.py', path: `${unc}\\a\\b.py`, type: 'file' }, m)
    expect(screen.getByTitle('git: A')).toBeInTheDocument()
  })

  it('still marks a POSIX path (guarded sibling)', () => {
    const posix = new Map<string, GitInfo>([
      ['/srv/p', { repoRoot: '/srv/p', branch: 'main', statuses: { 'src/a.py': 'M' } }],
    ])
    renderNode({ name: 'a.py', path: '/srv/p/src/a.py', type: 'file' }, posix)
    expect(screen.getByTitle('git: M')).toBeInTheDocument()
  })
})

describe('path bar branch for a folder inside a repo on a Windows gateway', () => {
  beforeEach(() => {
    localStorage.clear()
    const sub = `${ROOT}\\sub`
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      folderTabs: [{ id: 'ft-s', rootPath: sub, label: '', expanded: { [sub]: true } }],
    }))
    vi.mocked(fileExplorerApi.health).mockResolvedValue({ allowedRoots: [ROOT], home: ROOT })
    vi.mocked(fileExplorerApi.tree).mockResolvedValue({ entries: [] })
    vi.mocked(fileExplorerApi.resolve).mockResolvedValue({ exists: true, type: 'dir' })
    vi.mocked(fileExplorerApi.gitStatus).mockResolvedValue({
      repoRoot: ROOT, branch: 'enclosing', statuses: { 'sub/a.txt': 'M' },
    })
  })

  it('shows the enclosing repo branch', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
    render(<QueryClientProvider client={qc}><FileExplorerPage /></QueryClientProvider>)
    await waitFor(() => expect(screen.getByText('enclosing')).toBeInTheDocument())
  })
})
