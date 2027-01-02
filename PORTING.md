# Porting notes: built-in → external app

This repository was ported from Kiro Crew's built-in app at
`src/kiro_crew/apps/builtins/file_explorer/` (KiroCrew `main` at `390c5315be`),
its dashboard page at `website/src/apps/file-explorer/`, its store art at
`website/public/app-assets/file-explorer/`, and its tests: the two under the
app's own `tests/`, `test/test_file_explorer_app.py`, the file-explorer cases of
`test/test_windows_extended_prefix_containment.py`, `test/test_dashboard_file_io.py`,
`test/test_dashboard_snapshot.py` and `test/test_builtin_backend_address_reuse.py`,
and the eight `website/src/test/` files named in [Tests](#tests) plus the
file-explorer cases of three cross-site suites.

Line numbers below refer to that commit unless they name a file in this
repository. "Gap" means something the built-in gets from Kiro Crew that an
external app has no public way to get today. Each gap is a Kiro Crew change, not
a change here.

## What carried over unchanged

- `app.json` `name` (`file-explorer`), `permissions`
  (`api: ["/apps/file-explorer/api"]`), `platform`, `defaultEnabled` (`false`),
  every display field, `useCases` and `configuration`.
  `tests/test_manifest_contract.py` compares them with the built-in's manifest
  (`tests/fixtures/builtin-app.json`), because adoption refuses a manifest that
  would widen a grant or force the app off. The `version` started equal to the
  built-in's (`1.0.0`) and only moves up: adoption matches it against Kiro
  Crew's pin of one commit here, and a later commit's patch bump is what shows
  an adopted user the update. See [Fixes since the port](#fixes-since-the-port).
- The backend's process model: a stdlib `ThreadingHTTPServer` the gateway spawns
  and reverse-proxies at `/apps/file-explorer/api/*`, with `port: "auto"` and
  `healthCheck: "/health"`. Every route, its query parameters, validation and
  response shape, the allow-list of roots, the credential and crew-home fences,
  the ignore lists, both search engines and the git-status parser are the
  built-in's `server.py` line for line: `diff` against it shows only the host
  bridge, the `/health` changes, the git status checks (config pins, hook names,
  filter refusal) and the two changes in the table below.
- The page's markup, class strings, CSS (`ui/src/styles.ts`), keyboard shortcuts
  and behaviour, including the saved-state key `kc:file-explorer:state:v2`, so an
  existing user's open folders and tabs come back.

## What changed, and why

| Built-in | Here | Why |
|---|---|---|
| `"backend": {"entryPoint": "kiro_crew.apps.builtins.file_explorer.server"}` (`app.json:45`) | `"entryPoint": "backend/server.py"` | A module-style entry resolves only inside the Kiro Crew package (`apps/manifest.py` `is_module_style_entry_point`, `apps/backend.py:450-459` `shipped_builtin_module_path`). A file entry inside the app's own tree is the external form. |
| A spawned backend | Still a spawned backend, **not** `backend.hooks` | Deliberate. The launcher wraps every app backend in the OS sandbox and the cgroup ceiling at spawn (`apps/backend.py:1228`, `:1254`), so a file browser that runs as its own process keeps the credential-home masks under it. In-gateway hooks would run the same reads inside the gateway process with no OS fence at all. It also keeps the proxy path, and therefore `permissions.api`, identical to the built-in's, so adoption is not a grant change. The App Kit level-1 seams (`ctx.require_owner`, `ctx.embed`, `ctx.sdk_level`) are hook-context members and have no consumer in a spawned backend; the app is read-only, so it has no write to gate. |
| `from kiro_crew... import ...` at module top (`server.py:49-61`) | One module, `backend/_host.py`, that names only the public backend SDK (`kiro_crew.apps.backend_sdk`) and looks it up by name | See [Host bridge](#host-bridge-the-public-backend-sdk). |
| `verify_proxy_request` (`kiro_crew.apps.proxy_auth`) on the v1 `X-KiroCrew-Proxy` header | `backend/proxy_signature.py`: the v2 `X-KiroCrew-Proxy-V2` signature and its `X-KiroCrew-Proxy-Nonce`, checked with the standard library from the documented wire contract, each nonce accepted once | No host module but the backend SDK is named, and a copy of a signed request sent again inside its 60-second window is refused, which the v1 header could not tell. Every gateway that has the backend SDK at level 46 sends both headers. |
| `platform_compat.IS_POSIX`, `strip_extended_length_prefix`, `tcc_protected_dirs_for_walk` (`server.py:49`) | `_Platform` (`backend/server.py:207-243`) | Three small pure helpers, re-stated with the same behaviour rather than imported. |
| `boot_platform(KiroCrewConfig.load())` in `main()` (`server.py:1387-1393`) | No boot call | The backend SDK resolves the platform context its sandbox and audit names read on their first use (App Kit level 21). |
| `sel().log_api_access(caller="file-explorer", ..., source="builtin-app")` (`server.py:485-491`) | `audit_log().record(operation, outcome, resources=...)` | The backend SDK's writer: the row is attributed `app:file-explorer`, the operation is `file-explorer.<operation>`, the source is `app` and every field is redacted. This copy is an installed app, so it does not claim to be a built-in. |
| `safe_read_file_bytes` / `safe_read_prefix` | `read_bytes_nofollow` / `read_prefix_nofollow` | The gateway's no-follow reads also refuse a hardlinked file, so a hardlink to a file outside the folder a person browses shows **access denied** instead of its bytes. That is the tightening the campaign ruling M1 accepted for this app. |
| `/health` | Adds `hostGaps: []` | Names any host capability this process could not import, so an operator can see why something is refused. |
| `/health` `version` hard-coded as `"0.2.1"` (`server.py:1042`) | Read once from this repository's `app.json` (`null` if it cannot be read) | The probe names the release that is installed. The built-in's literal never moved with its manifest, so here it read `0.2.1` on a `1.0.2` install. Nothing in Kiro Crew reads the field. |
| `iconUrl` / `heroImage*` as absolute `/app-assets/...` SVGs (`app.json:49-53`) | `iconPath` / `iconPathDark` / `heroImage*` / `screenshots` as repo-relative PNGs under `assets/` | A registry app's art is repo-relative, and the catalog's publish step refuses SVG for a non-builtin source. The hero PNGs were rendered from the built-in SVGs (heroes at 1200×675; detail banners at 1200×288). The original SVGs are kept beside them. A PNG cannot take the theme's colours as the built-in icon does, so the icon is two opaque 512×512 tiles, one per theme, with their drawings in `assets/icon-light.svg` and `assets/icon-dark.svg` (since 1.1.2). The store screenshot is the README's light hero. |
| `ui.pages` `[{"route": "/file-explorer", "icon": "FolderTree"}]`, page compiled into the dashboard (`app.json:35-42`, `website/src/apps/builtinRegistry.ts:55`) | `ui.entry: "dist/index.mjs"` (a committed ESM bundle built from `ui/src/`), `ui.pages` `[{"route": "/apps/file-explorer", "label": "Files", "opensPathParam": "path"}]`, no `icon` | An installed app ships its page as a bundle AppHost loads. The legacy `/file-explorer` route, nav id and `FolderTree` glyph of an ADOPTED record come from Kiro Crew's adoption pin (`legacyNav`), never from this manifest, so a fresh install cannot claim them. `opensPathParam` (App Kit level 21, since 1.0.3) is the query parameter the page reads a path from, which the built-in declared in Kiro Crew's own page registry: the file viewer's **Open in Files** finds the page through it, at `/apps/file-explorer` or an adopted record's legacy route. |
| App Store copy keys in the dashboard catalogs (`apps.fileExplorer.manifest.*`) | `l10n` block in `app.json`, one entry per shipped non-English locale | The listing copy travels with the app. It is the `manifest` subtree of `ui/i18n/<locale>.json`, kept equal by a test. |
| `git -C <repo> rev-parse --abbrev-ref HEAD` and `git -C <repo> status --porcelain=1 -z`, with no config pins | Both calls pin `core.fsmonitor=`, `core.hooksPath` and `core.attributesFile` to the null device and `diff.textconv=`, set `GIT_ATTR_NOSYSTEM=1` and turn off the hooks the repository names in its config; no git runs in a repository whose own config names a filter driver (since 1.0.5). Both calls also set `GIT_NO_LAZY_FETCH=1` and an empty `GIT_ALLOW_PROTOCOL`, so a partial clone fetches nothing; where a submodule's own config names a filter driver, or cannot be checked, `status` adds `--ignore-submodules=dirty` and the page says so | The dashboard's Git panel pins the same and refuses the same top-level filter drivers. |
| Home, temp, `/home`, `/opt` and `/workplace` as the only roots | Also the folders the operator lists in `<data home>/apps/file-explorer/data/operator/browsing-roots.json`, read once at startup (`backend/server.py` `_configured_extra_roots`). `app.json` declares `operator/` in `credentialMasks` (App Kit level 8 for a folder, below the level 46 this app needs, so `minKiroCrewVersion` stays) | A project on another drive could not be opened. The list is not in the app's `config.json`, because agents and the gateway's app-config route can write that file, and an agent must not widen what Files reaches. The gateway hides the folder from agents and gives it back to this backend alone, which opens the list itself, since the SDK's reads refuse a masked path. |
| No `minKiroCrewVersion` | `"minKiroCrewVersion": "0.15.0"` (since 1.0.4; `0.12.0` before) | The first stable Kiro Crew release with App Kit level 46, which `backend/_host.py` needs (`REQUIRED_SDK_LEVEL`); 0.14.x ships level 20, where every path is refused. `0.12.0` was the first whose dashboard reads `l10n` and whose adoption can carry this record. |

## Host bridge: the public backend SDK

The backend runs under the gateway's own interpreter (it has no
`requirements.txt`, so no app venv is made), so it can use the host's own
security code instead of copying it, which would drift from the policy every
other Kiro Crew surface enforces. Since 1.0.3 it reaches that code only through
Kiro Crew's public backend SDK, `kiro_crew.apps.backend_sdk` (App Kit
`api-reference.md`, "Backend SDK"), named once in `backend/_host.py` and looked
up by that name. Every name it takes was published by App Kit level 46 at the
latest, and an SDK that is absent or reports a lower level counts as providing
none of them. A missing name never widens access. `tests/test_no_host_imports.py`
pins the list, each name's level, and that no other module names `kiro_crew`;
`tests/test_host_bridge.py` pins the behaviour with no host, an older host, a
host missing one name and a host with every name.

| Built-in import | Backend SDK name (level) | Use | Without it |
|---|---|---|---|
| `kiro_crew.security.is_sensitive_path` | `is_sensitive_path` (7) | The shared credential fence, on every resolved path | Every path is treated as sensitive: 403 |
| `kiro_crew.hooks.safe_read_file_bytes` | `read_bytes_nofollow` (7) | The link-safe, descriptor-checked read behind image previews and the in-process search; it also refuses a hardlinked file | Every read is refused: 403 |
| `kiro_crew.hooks.{safe_read_prefix, FileTooLargeError}` | `read_prefix_nofollow` (46), `FileTooLargeError` (7) | The same read, stopped after N bytes: the binary sniff and the text preview, so a file past the host's 50 MB whole-file cap still previews; and the error that cap raises, which the in-process search skips | Every text read is refused: 403 |
| `kiro_crew.github_runner.validate_provider_executable` | `vetted_executable` (46) | The provenance check the host's own file search runs on the `rg` it finds on `PATH`, which can reach a tree the agent writes | No `rg` is run: search uses the in-process engine |
| `kiro_crew.sandbox.{wrap_argv, cgroup_scope_argv, run_limited, SandboxUnavailableError}` | `run_sandboxed`, `SandboxUnavailableError` (7) | The OS sandbox (the `standard` tier), the scrubbed environment and the cgroup ceiling for the `git` and `rg` children | `git` is never run: `/git-status` answers the built-in's typed 503 `sandbox_unavailable`; search uses the in-process engine |
| none (since 1.0.5) | `git_hook_disable_args`, `GitHookScanError` (17) | The `-c` entries that turn off each hook the browsed repository names in its own config (`hook.<name>.command`), which `core.hooksPath` does not reach, listed at the `standard` tier with the git call's environment | `git` is never run |
| none (since 1.0.5) | `checkout_filter_reason` (22) | The gateway's check for a content filter driver the repository's own config names (`filter.<name>.process`, `.smudge` or `.clean`; `git status` runs `.clean`), or a config it cannot read; any answer but none means no git runs there | `git` is never run |
| `kiro_crew.sel.sel` | `audit_log` (7) | The security event log, attributed to this app | The audit line goes to this process's own log |
| `kiro_crew.platform.boot_platform`, `kiro_crew.config.loader.KiroCrewConfig` | none | The platform context the sandbox reads | Not needed: the SDK resolves it |
| `kiro_crew.apps.proxy_auth.verify_proxy_request` | none | The gateway's signature on every proxied request (CWE-306) | Checked here, `backend/proxy_signature.py` (see above). Without the secret every route but `/health` answers 401 |

`/health` reports any name it could not take as `hostGaps`.

CI's host contract job installs Kiro Crew at the merge that publishes level 46
(`tests/requirements-host.txt`) and holds the backend to it: each name is
published at the level pinned, the gateway's own signer passes this app's proxy
check, and a hardlinked file reads as access denied.

## Remaining gaps

1. **A public backend seam for spawned app processes.** Closed in 1.0.3: the
   backend reaches the host only through the backend SDK at App Kit level 46
   ([Host bridge](#host-bridge-the-public-backend-sdk)). Kiro Crew's own comments
   that name this app as a reader are reworded when it deletes its copy.
2. **Execution trust.** A built-in's spawned backend is admitted without a grant
   (`apps/backend.py:463-473`, `is_builtin_app`). This copy's backend starts only
   when the operator trusts it (`agent.apps_trusted`, or
   `agent.apps_allow_third_party`), and it is subject to the third-party
   revocation sweep. For an existing user, Kiro Crew's adoption writes that grant
   for this repository in the same transaction that moves the record; a fresh
   install goes through the normal trust dialog.
3. **"Open with default app" and "Reveal in file manager".** The built-in's
   viewer overflow (`FileViewer.tsx:13`, `:99-127`) called Kiro Crew's
   `revealPath` (`website/src/api/client/files.ts:153`), a route outside this
   app's `permissions.api`. Adding it would widen the grant, which adoption
   refuses, so the overflow offers **Download** only. Closing this needs an App
   SDK reveal action the host gates itself.
4. **Relative images inside rendered markdown.** The built-in wrapped the
   renderer in `BasePathCtx` (`FileViewer.tsx:3`, `:36`) so `![](diagram.png)`
   loaded from beside the file. The App SDK exports `MarkdownRenderer` but not
   that context (`website/src/kirocrew-ui/index.ts`), so such an image shows its
   fallback (`ui/src/FileViewer.tsx:30-37`).
5. **Syntax highlighting for extensions only the host knows.** The built-in asked
   `utils/highlightLanguages.highlightLanguageForExtension` (`FileViewer.tsx:12`,
   `:40`) for extensions outside its own table. This copy uses its own
   `LANG_BY_EXT` (`ui/src/constants.ts`) and shows anything else as plain text.
6. **Context menu and dropdown primitives.** The dashboard's `context-menu` and
   `dropdown-menu` components (`FileExplorerPage.tsx:11`, `FileViewer.tsx:6-8`)
   are not in the UI SDK; `ui/src/lib/Menu.tsx` is a small local menu with the
   same items, roles and keyboard handling. Likewise `usePointerDrag`,
   `usePointerMotion`, `useScrollEdges`, `useWheelToHorizontal` and `useIsMobile`
   are copied into `ui/src/lib/`, and `fmtBytes` / `fmtDateTimeNumeric` are
   rebuilt on the SDK's `fmtNumber` and `activeLocale` (`ui/src/lib/format.ts`).
7. **Deep link while the page is open.** The built-in watched `?path=` through
   the dashboard router (`FileExplorerPage.tsx:70-81`). A bundle cannot import
   the router, so `ui/src/lib/useDeepLinkParam.ts` reads `window.location` on
   every render and on `popstate`. A second link to an already-open page is taken
   when the host re-renders that route.
8. **Core still imports this app's frontend.** Closed: those helpers moved into
   Kiro Crew's core, and its file viewer builds the **Open in Files** link from the
   page this manifest's `opensPathParam` names (1.0.3), at whichever route the app
   opens at. The link builder is not carried here: this repository only reads the
   link.
9. **Synced saved state.** Kiro Crew syncs `kc:file-explorer:state:v2` across a
   user's browsers because its ui-prefs allowlist names it
   (`website/src/lib/uiPrefs.ts:412`, `:479`), which is core hard-coding this
   app. The bundle keeps writing the same `localStorage` key, so an existing
   user's tabs survive either way; keeping them synced after the built-in leaves
   needs a generic per-app synced-prefs seam (or the SDK's view-state store).
10. **Edition declaration and core fixtures.** `platform/defaults.py:496-498`
    (`DefaultAppsLoader.bundled_app_names` returns `file_explorer`) and the core
    tests that use this app as the canonical shipped built-in
    (`test/test_app_execution.py`, `test/test_trusted_apps_api.py`,
    `test/test_app_backend.py`, `test/test_builtin_backend_address_reuse.py:36`,
    `test/test_builtin_app_platform_declarations.py`,
    `test/test_host_isolation_floor.py:1025`) need re-pointing when the built-in
    is removed. Kiro Crew's `test/test_dashboard_file_io.py:251` compares its
    binary-extension list with this app's module; this side pins the same list
    against a snapshot (`tests/fixtures/core-binary-exts.json`,
    `tests/test_core_parity.py`), and the Kiro Crew half needs its own pin.
11. **Styles.** The page keeps a few Tailwind utility class strings from the
    built-in (`h-full w-full`, `min-w-0`, `p-4`, `shrink-0 text-muted`,
    `whitespace-normal`). They render because the dashboard's stylesheet still
    carries them while the compiled built-in page ships with Kiro Crew.
12. **Store listing localization.** The catalog's publish step does not carry
    `l10n` yet, so a store row that is not installed shows the English fields. An
    installed copy is localized from its own manifest.
13. **Sidebar icon on a fresh install.** The Lucide `FolderTree` glyph and the
    `/file-explorer` route are shown only for an adopted record (from Kiro Crew's
    pin). A fresh install from the App Store lives at `/apps/file-explorer` with
    the `iconPath` image.
14. **Author.** `app.json` keeps `"author": "kirocrew"`, the built-in's value.
    The catalog's publish step refuses a manifest-asserted reserved author, so
    attribution is stated on the catalog row.

## UI

The page is `ui/src/`, ported from `website/src/apps/file-explorer/` with the
same markup, class strings and behaviour. `npm run build` in `ui/` writes the
committed `ui/dist/index.mjs`; CI rebuilds it and fails on a difference. Every
SDK name the bundle imports exists on a host before App Kit level 1, so it needs
no namespace feature checks (`tests/test_manifest_contract.py` reads the built
file).

| Built-in | Here |
|---|---|
| `fetch('/apps/file-explorer/api/...')` + `api/apiError.toApiError` (`api.ts`) | `fileExplorerApi` over `useAppApi()`, the host's client scoped to `permissions.api`, bound once by the root component (`ui/src/api.ts`). A refusal is a `FileExplorerApiError` carrying the backend's sentence, the status and the gateway's `code` |
| `useAppDispatch` + `setPendingInput(message)`, then `navigate('/chat?prefill=1')` (`FileExplorerPage.tsx:415-420`) | `useChatLauncher().openChat({ message, autoSend: false })`: a new chat with the prompt staged in its box |
| `react-router-dom` `useNavigate` / `useSearchParams` | SDK `useNavigate`; `ui/src/lib/useDeepLinkParam.ts` (gap 7) |
| `components/ui` (`Btn`, `EmptyState`, `Skeleton`), `ErrorNotice`, `Clickable`, `MarkdownRenderer`, `hooks/useImeGuard` | The same components from `@kirocrew/app-sdk/ui`, `useImeGuard` from `@kirocrew/app-sdk` |
| `components/ui/context-menu`, `components/ui/dropdown-menu` | `ui/src/lib/Menu.tsx` (gap 6) |
| `components/FilePathMenu` reveal/open actions | Not carried (gap 3) |
| `hooks/*`, `utils/clipboard`, `utils/commandModifier`, `utils/pathBasename`, `utils/fileReadUrl.isAbsolutePath`, `utils/safeStorage`, `i18n/format` | `ui/src/lib/` (gap 6) |
| `i18n/t.i18nT` with keys in the dashboard's catalogs | `i18nT` in `ui/src/i18n.ts` over the app's own catalogs, `ui/i18n/<locale>.json` for all 12 dashboard locales: the `apps.fileExplorer.*` subtree copied from Kiro Crew (English from `en.json` plus `en.manual.json`), plus five borrowed host strings under `common.*` (the disabled-app notice, **Apps**, **Dismiss**, and the plural result count). Exact locale, then base language, then English; plural forms by `Intl.PluralRules` |

## Tests

| Built-in test | Here | Change |
|---|---|---|
| `test/test_file_explorer_app.py` | `tests/test_server.py` | Imports `backend.server`. The autouse fixture also stands in for the host's safe read and cgroup wrapper, which the in-tree run got from the real Kiro Crew. `test_main_boots_platform_before_serving` patches `_boot_host_platform`. Adds the audit-source case. |
| `apps/builtins/file_explorer/tests/test_allowed_roots_platform.py`, `test_windows_subprocess_encoding.py` | same names under `tests/` | Import path only. |
| `test/test_windows_extended_prefix_containment.py` (file-explorer case), `test/test_dashboard_file_io.py:251`, `test/test_dashboard_snapshot.py:1046`, `test/test_builtin_backend_address_reuse.py` (file-explorer row) | `tests/test_core_parity.py` | Pinned against snapshots of the Kiro Crew values. Adds a loopback listener test: unsigned, forged and wrong-target requests are refused, a signed one is served, health stays open. |
| (none) | `tests/test_host_bridge.py`, `tests/test_manifest_contract.py` | The host bridge with no host and with a stand-in host; the manifest, bundle and tree adoption needs. |
| `website/src/test/fileExplorerComponents.test.tsx` | `ui/tests/components.test.tsx` | No Redux or router wrapper. "Chat about this file" asserts the launcher call. |
| `website/src/test/FileExplorerPageCoverage.test.tsx` | `ui/tests/pageCoverage.test.tsx` | The six "reveal in the host file manager" cases are dropped with that action (gap 3); the action-row case stays, with Download in the overflow. |
| `website/src/test/FileExplorerPage.deepLink.test.tsx` | `ui/tests/pageDeepLink.test.tsx` | Sets and reads the real URL instead of a `MemoryRouter`; a re-issued link arrives by `popstate`. |
| `website/src/test/FileExplorerApiCov80.test.ts`, the API cases of `fileExplorer.test.tsx` | `ui/tests/api.test.ts` | Assert the path handed to the scoped client; adds the error-code and pass-through cases. |
| `website/src/test/fileExplorer.test.tsx` (the rest) | `ui/tests/utils.test.tsx` | Import paths only. |
| `website/src/test/fileExplorerDeepLink.test.ts` | `ui/tests/deepLink.test.ts` | The two link-builder cases stay with Kiro Crew (gap 8). |
| `website/src/test/FileExplorerTabStripRenameFocus.test.tsx`, `fileExplorerTreeScroll.test.ts` | `ui/tests/tabStripRenameFocus.test.tsx`, `ui/tests/treeScroll.test.ts` | Import paths only. |
| File-explorer cases of `windowsBasenameSites.test.tsx`, `explorerNotebookNarrow.test.ts`, `ImeEnterGuardSites.test.tsx` | `ui/tests/sites.test.tsx` | The IME case drives a guard that declines the key instead of the host's composition latch. |
| (none) | `ui/tests/i18n.test.ts`, `ui/tests/lib.test.tsx` | Catalog coverage and plurals; the local menu, deep-link reader and path helpers. |

## Fixes since the port

Each fix that landed on the built-in after the port, carried here so a user on
this copy has it too. Kiro Crew `main` commits; the issue in brackets.

| Kiro Crew commit | What a user sees | Here |
|---|---|---|
| `39dfa400c6` (#27441) | A crewmate's own working files under the data folder's `members/` open, as they already did in the chat preview; the secret-holding siblings stay refused | `members` in `_KIROCREW_SAFE_SUBDIRS` |
| `c156fd72f4` (#27791) | On a Windows gateway, **Go to parent folder**, **Reveal parent** and open-by-path go to the real parent folder instead of `/` | `ui/src/utils.ts` `dirname` |
| `2b43356388` (#27823) | On a Windows gateway, a search hit is labelled relative to the searched folder, with no stray `\` and whatever the root's separator or case | `relativeToRoot` in `ui/src/lib/platform.ts` |
| `ee4efcede7` (#29853) | A text file over 50 MB previews its first 4 MB as **truncated** instead of failing; the in-process search skips it instead of failing | `safe_read_prefix` in the bridge |
| `73b24cac7b` (#18969) | **Ctrl+Shift+T** / **Cmd+Shift+T** is left to the dashboard's reopen-closed-chat command instead of also opening a folder tab | the shortcut handler in `ui/src/FileExplorerPage.tsx` |
| `3adab5e0c4` (#30503) | A folder with exactly 500 matches no longer says **(capped)** | `/search` keeps one result past the cap |
| `600ae6b0cf` (#10852) | Search never runs an `rg` that fails the host's provenance check, the query goes to `rg` on stdin instead of its command line, and a query with a line break returns nothing | `validate_provider_executable` in the bridge |
| `93a9c7faf9` (#32895) | A screen reader names a tree row with git changes by its status word ("app.py modified", or "git status UU" for a conflict) instead of the badge letter, in every shipped language | `gitBadge` in `ui/src/TreeNode.tsx` and the six `treeNode.git_*` keys in every `ui/i18n/` catalog (this repository's pull request #1) |
| none yet (#30739) | **Edit** on a long code file keeps the read view's height and scrolls with the panel, instead of stopping at about 25 lines (480px) with an empty panel below; a code block in chat keeps its cap | a `.mc-fe-code-file` container around a code file in `ui/src/FileViewer.tsx`, whose rule in `ui/src/styles.ts` lifts the host editor's `max-h-[480px]` utility class. It targets a host class name: should the host rename it, the cap comes back and nothing else changes |

The tests each fix added are under `tests/` and `ui/tests/`.

Since Kiro Crew pinned 1.0.2 (`22c0a332bd7`, kirodotdev/KiroCrew#33620), one core
commit changed the built-in copy (`git log 22c0a332bd7..origin/main --
src/kiro_crew/apps/builtins/file_explorer website/src/apps/file-explorer
website/public/app-assets/file-explorer`, checked against `main` at `a292e9a7d26`):
`7293d8d5c49` (kirodotdev/KiroCrew#44565), which builds the built-in's test URL
queries from a mapping so a `+` in `TMPDIR` reaches the handler. It changes only
that test file's helpers; nothing to port. The four fixes above from
kirodotdev/KiroCrew#30177, #30445, #30505 and #32916 landed before that pin and
were checked again against this tree for 1.0.3: `server.py` here differs from the
built-in's only in the host bridge and the `/health` fields, and `gitBadge` and the
six `treeNode.git_*` keys in every catalog match the built-in's.

## Verified against a real gateway

Before publishing, a renamed copy of this tree (`file-explorer-verify`, with its
`permissions.api` and the bundle's API prefix renamed to match, because a gateway
that ships the built-in cannot install a second app named `file-explorer`) was
installed into an isolated Kiro Crew gateway from `main` at `390c5315be`,
trusted and enabled. The gateway spawned `backend/server.py` inside its sandbox
with `hostGaps: []`; tree, read, git status and search answered through the
signed proxy; `~/.ssh/id_rsa` and `/etc/hostname` were refused with 403; and the
bundle loaded at `/apps/file-explorer-verify`, listed the tree, rendered a
markdown file and opened the context menu and the overflow menu.

## What Kiro Crew keeps doing

The release that adds adoption still ships the built-in. A user's built-in
record moves onto this repository at the commit Kiro Crew pins, on the restart
after the tree is fetched and verified; a record that cannot move (offline, or
refused by the operator's admission policy) keeps running the built-in copy,
unchanged. The KiroCrewApps catalog row switches from `builtin` to `git` at that
same commit in the same release. Removing the built-in from Kiro Crew is a later
release, after gaps 1, 3, 8, 9 and 11 above are closed.

## Release handoff: one commit for both pins

The adoption pin and the catalog row must name the same commit, and that commit
must be the ported tree.

1. Call this repository's `main` head, a full 40-hex SHA, `C`
   (`git rev-parse HEAD`).
2. In the Kiro Crew release PR that adds adoption, run
   `python3 scripts/adoption_pin.py compute <this URL> C` and add the row it
   prints (commit, `treeSha256`, `archiveSha256`, `legacyNav`) to
   `src/kiro_crew/apps/adoption-pins.json`; then
   `python3 scripts/adoption_pin.py verify`. Until that row exists the release
   adopts nothing, and the catalog row must not switch.
3. The KiroCrewApps row for `file-explorer` switches to `"type": "git"`, this
   URL, `"ref": "C"`. Never a branch name or a placeholder.
4. Check that both files name the same `C`, and that GitHub serves it: in a
   fresh clone, `git fetch origin C` succeeds and `git cat-file -t C` prints
   `commit`.
5. The catalog PR stays a draft, labelled hold-for-release, until the Kiro Crew
   release that ships adoption is published.
