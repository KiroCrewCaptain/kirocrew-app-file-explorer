import { i18nT } from './i18n'
import type { GitInfo } from './types'

/** What to say where marks may be missing, so that no mark does not read as no change. */
export function gitNotice(info: GitInfo | null | undefined): string | null {
  if (info?.status_error) return i18nT('pathBar.git_not_checked')
  if (info?.submodules_unchecked) return i18nT('pathBar.git_submodules_not_checked')
  return null
}
