/**
 * Git folds a folder that holds only untracked files into ONE status entry with
 * a trailing slash (`?? newdir/`), so the tree must mark the folder and every
 * file under it as untracked, not mark the folder "modified" and leave its
 * files bare.
 */
import { describe, it, expect } from 'vitest'
import { screen } from '@testing-library/react'
import TreeNode from '../src/TreeNode'
import type { TreeEntry, GitInfo } from '../src/types'
import { renderWithProviders } from './helpers'

const ROOT = '/srv/u/project'
const dir: TreeEntry = {
  name: 'newdir',
  path: `${ROOT}/newdir`,
  type: 'dir',
  children: [
    { name: 'a.txt', path: `${ROOT}/newdir/a.txt`, type: 'file' },
    {
      name: 'inner',
      path: `${ROOT}/newdir/inner`,
      type: 'dir',
      children: [{ name: 'b.txt', path: `${ROOT}/newdir/inner/b.txt`, type: 'file' }],
    },
  ],
}
// Its name starts with `newdir`, so only the `/` keeps it out of `newdir/`.
const sibling: TreeEntry = {
  name: 'newdir2',
  path: `${ROOT}/newdir2`,
  type: 'dir',
  children: [{ name: 'c.txt', path: `${ROOT}/newdir2/c.txt`, type: 'file' }],
}

function walk(node: TreeEntry): TreeEntry[] {
  return [node, ...(node.children ?? []).flatMap(walk)]
}

function renderTree(statuses: Record<string, string>, node: TreeEntry = dir) {
  const gitMap = new Map<string, GitInfo>([[ROOT, { repoRoot: ROOT, branch: 'main', statuses }]])
  const expanded = Object.fromEntries(walk(node).filter((n) => n.type === 'dir').map((n) => [n.path, true]))
  return renderWithProviders(
    <TreeNode
      node={node}
      depth={0}
      expanded={expanded}
      toggleExpand={() => {}}
      selectedPath=""
      onSelect={() => {}}
      gitMap={gitMap}
    />,
  )
}

describe('tree git marks for a folder git reports as one untracked entry', () => {
  it('marks the folder and every file and folder under it as untracked', () => {
    renderTree({ 'newdir/': '??' })
    for (const n of walk(dir)) {
      expect(screen.getByRole('button', { name: `${n.name} untracked` })).toBeInTheDocument()
    }
  })

  it('leaves a sibling whose name starts with the folder name bare', () => {
    renderTree({ 'newdir/': '??' }, sibling)
    expect(screen.getByRole('button', { name: 'newdir2' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'c.txt' })).toBeInTheDocument()
  })

  it('a new folder inside a tracked folder marks only itself and below as untracked', () => {
    renderTree({ 'newdir/inner/': '??' })
    expect(screen.getByRole('button', { name: 'newdir modified' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'inner untracked' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'b.txt untracked' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'a.txt' })).toBeInTheDocument()
  })

  it('a file entry still marks only that file, and a modified file still marks its folder', () => {
    renderTree({ 'newdir/a.txt': 'M' })
    expect(screen.getByRole('button', { name: 'a.txt modified' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'newdir modified' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'b.txt' })).toBeInTheDocument()
  })
})
