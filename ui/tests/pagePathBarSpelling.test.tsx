/**
 * A folder tab re-rooted from the path bar is stored under the backend's own
 * spelling of the folder (`resolve`'s `path`), as a deep link already does, not
 * under the string the person typed. A `~/src` root is outside every allowed
 * root to the page's own containment check, so it loses the repo's branch badge
 * and is reset to the home folder when the page is reopened.
 */
import { describe, it, expect, beforeEach, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from './helpers'

vi.mock('../src/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../src/api')>()),
  fileExplorerApi: {
    health: vi.fn(),
    tree: vi.fn(),
    read: vi.fn(),
    search: vi.fn(),
    gitStatus: vi.fn(),
    resolve: vi.fn(),
    complete: vi.fn(),
  },
}))

import { fileExplorerApi } from '../src/api'
import { STORAGE_KEY } from '../src/constants'
import FileExplorerPage from '../src/FileExplorerPage'

const ROOT = '/srv/u'

const renderPage = () => renderWithProviders(<FileExplorerPage />)

async function navigateTo(path: string) {
  await userEvent.click(screen.getByTitle('Click to edit path'))
  const input = screen.getByLabelText('Folder path')
  await userEvent.clear(input)
  await userEvent.type(input, `${path}{Enter}`)
}

const savedRoots = () => {
  const raw = localStorage.getItem(STORAGE_KEY)
  return raw ? (JSON.parse(raw).folderTabs as { rootPath: string }[]).map((t) => t.rootPath) : []
}

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  vi.mocked(fileExplorerApi.health).mockResolvedValue({ allowedRoots: [ROOT], home: ROOT })
  vi.mocked(fileExplorerApi.tree).mockResolvedValue({ entries: [] })
  vi.mocked(fileExplorerApi.read).mockResolvedValue({ size: 0, mtime: 0, mime: 'text/plain', encoding: 'utf-8', content: '' })
  vi.mocked(fileExplorerApi.search).mockResolvedValue({ results: [], engine: 'rg', truncated: false })
  vi.mocked(fileExplorerApi.complete).mockResolvedValue({ entries: [] })
  vi.mocked(fileExplorerApi.gitStatus).mockResolvedValue({ repoRoot: ROOT, branch: 'main', statuses: {} })
  vi.mocked(fileExplorerApi.resolve).mockImplementation((p: string) =>
    Promise.resolve({ exists: true, type: 'dir', path: p.startsWith('~') ? ROOT + p.slice(1) : p }),
  )
})

describe('path bar spelling of a re-rooted folder tab', () => {
  it('saves the resolved folder, not the typed ~ spelling', async () => {
    renderPage()
    await waitFor(() => expect(document.querySelector('.mc-fe-tree')).toBeInTheDocument())
    await navigateTo('~/src')
    await waitFor(() => expect(fileExplorerApi.tree).toHaveBeenCalledWith(expect.stringMatching(/src$/), 2))
    await waitFor(() => expect(savedRoots()).toEqual([`${ROOT}/src`]))
  })

  it('still shows the repo branch for a ~ folder inside the repo', async () => {
    renderPage()
    await waitFor(() => expect(document.querySelector('.mc-fe-tree')).toBeInTheDocument())
    await navigateTo('~/src')
    await waitFor(() => expect(fileExplorerApi.tree).toHaveBeenCalledWith(expect.stringMatching(/src$/), 2))
    await waitFor(() => expect(document.querySelector('.mc-fe-branch')?.textContent).toContain('main'))
  })

  it('reopens the folder the person typed as ~/src on the next visit', async () => {
    const first = renderPage()
    await waitFor(() => expect(document.querySelector('.mc-fe-tree')).toBeInTheDocument())
    await navigateTo('~/src')
    await waitFor(() => expect(savedRoots()).toHaveLength(1))
    await waitFor(() => expect(savedRoots()[0]).toMatch(/src$/))
    first.unmount()
    vi.mocked(fileExplorerApi.tree).mockClear()
    renderPage()
    await waitFor(() => expect(fileExplorerApi.tree).toHaveBeenCalled())
    expect(vi.mocked(fileExplorerApi.tree).mock.calls[0][0]).toBe(`${ROOT}/src`)
  })

  it('roots a ~ file path at the resolved parent folder', async () => {
    vi.mocked(fileExplorerApi.resolve).mockResolvedValue({ exists: true, type: 'file', path: `${ROOT}/src/a.txt` })
    renderPage()
    await waitFor(() => expect(document.querySelector('.mc-fe-tree')).toBeInTheDocument())
    await navigateTo('~/src/a.txt')
    await waitFor(() => expect(savedRoots()).toEqual([`${ROOT}/src`]))
    await waitFor(() => expect(fileExplorerApi.read).toHaveBeenCalledWith(`${ROOT}/src/a.txt`))
  })

  it('saves a folder typed through a symlink under the folder the backend resolved', async () => {
    vi.mocked(fileExplorerApi.resolve).mockResolvedValue({ exists: true, type: 'dir', path: `${ROOT}/src` })
    renderPage()
    await waitFor(() => expect(document.querySelector('.mc-fe-tree')).toBeInTheDocument())
    await navigateTo('/srv/link/src')
    await waitFor(() => expect(savedRoots()).toEqual([`${ROOT}/src`]))
  })

  it('roots a ~ path that does not exist yet at the resolved spelling', async () => {
    vi.mocked(fileExplorerApi.resolve).mockResolvedValue({ exists: false, type: 'missing', path: `${ROOT}/nope` })
    renderPage()
    await waitFor(() => expect(document.querySelector('.mc-fe-tree')).toBeInTheDocument())
    await navigateTo('~/nope')
    await waitFor(() => expect(savedRoots()).toEqual([`${ROOT}/nope`]))
  })

  it('keeps an absolute typed path as it is (guarded sibling)', async () => {
    renderPage()
    await waitFor(() => expect(document.querySelector('.mc-fe-tree')).toBeInTheDocument())
    await navigateTo('/srv/u/src')
    await waitFor(() => expect(savedRoots()).toEqual([`${ROOT}/src`]))
  })
})
