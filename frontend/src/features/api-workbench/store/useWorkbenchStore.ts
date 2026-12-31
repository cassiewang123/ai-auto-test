import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';
import type { TestCase } from '../../../types';
import {
  createEmptyDraft,
  isDraftEqual,
  stripDraftForPersist,
  testCaseToDraft,
} from '../utils/draftMapper';
import type {
  RequestDraft,
  RequestTabSection,
  ResponseTabSection,
  SessionCookieItem,
  SidebarMode,
  SplitDirection,
  TabRuntimeState,
  UtilityPanelKey,
  WorkbenchSubView,
  TitleEditOwner,
  WorkbenchTab,
} from './types';

export const WORKBENCH_STORAGE_KEY = 'airetest.apiWorkbench.v2';
const MAX_OPEN_TABS = 20;
const MAX_PERSISTED_DRAFT_BYTES = 128 * 1024;

let draftTabCounter = 0;

function nextDraftTabId(): string {
  draftTabCounter += 1;
  return `draft:${Date.now().toString(36)}-${draftTabCounter}`;
}

export function createEmptyRuntime(): TabRuntimeState {
  return {
    loading: false,
    lastResult: null,
    previousResult: null,
    diffOpen: false,
  };
}

export interface WorkbenchState {
  tabs: WorkbenchTab[];
  activeTabId: string | null;
  drafts: Record<string, RequestDraft>;
  /** 打开时的基线快照（仅内存，用于脏检测） */
  snapshots: Record<string, RequestDraft>;
  /** 运行态（仅内存，永不持久化） */
  runtime: Record<string, TabRuntimeState>;
  /** 调试会话 Cookie（仅内存，请求后自动捕获并随下次请求带上） */
  sessionCookies: SessionCookieItem[];
  splitDirection: SplitDirection;
  sidebarMode: SidebarMode;
  sidebarCollapsed: boolean;
  utilityPanel: UtilityPanelKey;
  /** 当前激活的标题重命名入口，保证内联标题编辑与目录树右键重命名同一时刻只激活一个 */
  titleEditOwner: TitleEditOwner | null;

  // Actions
  openCaseTab: (
    testCase: TestCase,
    opts?: { preview?: boolean; subView?: WorkbenchSubView; forceRefresh?: boolean }
  ) => string;
  openNewDraftTab: (initial?: Partial<RequestDraft>) => string;
  pinTab: (tabId: string) => void;
  setActiveTab: (tabId: string) => void;
  closeTab: (tabId: string) => void;
  closeOtherTabs: (tabId: string) => void;
  closeAllTabs: () => void;
  updateDraft: (
    tabId: string,
    patch: Partial<RequestDraft> | ((prev: RequestDraft) => RequestDraft)
  ) => void;
  hydrateCaseDraft: (caseId: string, testCase: TestCase) => void;
  /** 目录树重命名已落库：同步标签/草稿/快照标题并按真实差异重算 isDirty，返回是否覆盖了未保存的内联标题 */
  applySavedCaseTitle: (caseId: string, title: string) => boolean;
  markTabSaved: (tabId: string, savedCase: TestCase) => string;
  setSubView: (tabId: string, view: WorkbenchSubView) => void;
  setTabSection: (
    tabId: string,
    kind: 'request' | 'response',
    key: RequestTabSection | ResponseTabSection
  ) => void;
  setRuntime: (
    tabId: string,
    patch: Partial<TabRuntimeState> | ((prev: TabRuntimeState) => TabRuntimeState)
  ) => void;
  toggleSplitDirection: () => void;
  setSplitDirection: (dir: SplitDirection) => void;
  setSidebarMode: (mode: SidebarMode) => void;
  toggleSidebar: () => void;
  setSidebarCollapsed: (collapsed: boolean) => void;
  setUtilityPanel: (key: UtilityPanelKey) => void;
  setTitleEditOwner: (owner: TitleEditOwner | null) => void;
  setSessionCookies: (cookies: SessionCookieItem[]) => void;
  mergeSessionCookies: (incoming: SessionCookieItem[]) => void;
  removeSessionCookie: (name: string) => void;
  clearSessionCookies: () => void;
  resetAll: () => void;
}

function trimTabs(
  tabs: WorkbenchTab[],
  drafts: Record<string, RequestDraft>,
  snapshots: Record<string, RequestDraft>,
  runtime: Record<string, TabRuntimeState>
) {
  if (tabs.length <= MAX_OPEN_TABS) {
    return { tabs, drafts, snapshots, runtime };
  }
  const nextTabs = [...tabs];
  const nextDrafts = { ...drafts };
  const nextSnapshots = { ...snapshots };
  const nextRuntime = { ...runtime };

  while (nextTabs.length > MAX_OPEN_TABS) {
    // 优先淘汰非脏的预览态，再淘汰最旧的非脏标签，最后淘汰最旧标签
    let dropIndex = nextTabs.findIndex((t) => t.isPreview && !t.isDirty);
    if (dropIndex < 0) dropIndex = nextTabs.findIndex((t) => !t.isDirty);
    if (dropIndex < 0) dropIndex = 0;
    const [removed] = nextTabs.splice(dropIndex, 1);
    delete nextDrafts[removed.id];
    delete nextSnapshots[removed.id];
    nextRuntime[removed.id]?.abortController?.abort();
    delete nextRuntime[removed.id];
  }
  return {
    tabs: nextTabs,
    drafts: nextDrafts,
    snapshots: nextSnapshots,
    runtime: nextRuntime,
  };
}

const memoryFallback = new Map<string, string>();
const safeStorage: Storage = {
  get length() {
    try {
      return typeof localStorage !== 'undefined' && typeof localStorage?.getItem === 'function'
        ? localStorage.length
        : memoryFallback.size;
    } catch {
      return memoryFallback.size;
    }
  },
  clear() {
    try {
      if (typeof localStorage !== 'undefined' && typeof localStorage?.clear === 'function') {
        localStorage.clear();
        return;
      }
    } catch {
      // ignore
    }
    memoryFallback.clear();
  },
  getItem(key: string) {
    try {
      if (typeof localStorage !== 'undefined' && typeof localStorage?.getItem === 'function') {
        return localStorage.getItem(key);
      }
    } catch {
      // ignore
    }
    return memoryFallback.get(key) ?? null;
  },
  key(index: number) {
    try {
      if (typeof localStorage !== 'undefined' && typeof localStorage?.key === 'function') {
        return localStorage.key(index);
      }
    } catch {
      // ignore
    }
    return Array.from(memoryFallback.keys())[index] ?? null;
  },
  removeItem(key: string) {
    try {
      if (typeof localStorage !== 'undefined' && typeof localStorage?.removeItem === 'function') {
        localStorage.removeItem(key);
        return;
      }
    } catch {
      // ignore
    }
    memoryFallback.delete(key);
  },
  setItem(key: string, value: string) {
    try {
      if (typeof localStorage !== 'undefined' && typeof localStorage?.setItem === 'function') {
        localStorage.setItem(key, value);
        return;
      }
    } catch {
      // ignore
    }
    memoryFallback.set(key, value);
  },
};

export const useWorkbenchStore = create<WorkbenchState>()(
  persist(
    (set, get) => ({
      tabs: [],
      activeTabId: null,
      drafts: {},
      snapshots: {},
      runtime: {},
      sessionCookies: [],
      splitDirection: 'horizontal',
      sidebarMode: 'tree',
      sidebarCollapsed: false,
      utilityPanel: null,
      titleEditOwner: null,

      openCaseTab: (testCase, opts) => {
        const preview = opts?.preview ?? true;
        const subView = opts?.subView;
        const state = get();
        const existing = state.tabs.find((t) => t.id === testCase.id);
        if (existing) {
          const nextTabs = state.tabs.map((t) =>
            t.id === testCase.id
              ? {
                  ...t,
                  title: existing.isDirty ? t.title : testCase.title,
                  method: existing.isDirty ? t.method : (testCase.method || 'GET').toUpperCase(),
                  isPreview: preview ? t.isPreview : false,
                  activeSubView: subView ?? t.activeSubView,
                }
              : t
          );
          const updates: Partial<WorkbenchState> = {
            tabs: nextTabs,
            activeTabId: testCase.id,
          };
          if (opts?.forceRefresh || (!existing.isDirty && !state.drafts[testCase.id])) {
            const draft = testCaseToDraft(testCase);
            updates.drafts = { ...state.drafts, [testCase.id]: draft };
            updates.snapshots = { ...state.snapshots, [testCase.id]: draft };
          }
          set(updates);
          return testCase.id;
        }

        const draft = testCaseToDraft(testCase);
        const newTab: WorkbenchTab = {
          id: testCase.id,
          kind: 'case',
          caseId: testCase.id,
          title: testCase.title || '未命名接口',
          method: (testCase.method || 'GET').toUpperCase(),
          isPreview: preview,
          isDirty: false,
          activeSubView: subView ?? 'debug',
          activeRequestTab: draft.bodyMode !== 'none' ? 'body' : 'params',
          activeResponseTab: 'body',
          updatedAt: testCase.updated_at,
        };

        const nextTabs = [...state.tabs];
        const nextDrafts = { ...state.drafts };
        const nextSnapshots = { ...state.snapshots };
        const nextRuntime = { ...state.runtime };

        // 单击预览态复用已有预览 Tab（未脏）
        const previewIdx = preview
          ? nextTabs.findIndex((t) => t.isPreview && !t.isDirty)
          : -1;
        if (previewIdx >= 0) {
          const replaced = nextTabs[previewIdx];
          delete nextDrafts[replaced.id];
          delete nextSnapshots[replaced.id];
          nextRuntime[replaced.id]?.abortController?.abort();
          delete nextRuntime[replaced.id];
          nextTabs[previewIdx] = newTab;
        } else {
          nextTabs.push(newTab);
        }

        nextDrafts[testCase.id] = draft;
        nextSnapshots[testCase.id] = draft;
        nextRuntime[testCase.id] = nextRuntime[testCase.id] ?? createEmptyRuntime();

        const trimmed = trimTabs(nextTabs, nextDrafts, nextSnapshots, nextRuntime);
        set({
          tabs: trimmed.tabs,
          activeTabId: testCase.id,
          drafts: trimmed.drafts,
          snapshots: trimmed.snapshots,
          runtime: trimmed.runtime,
        });
        return testCase.id;
      },

      openNewDraftTab: (initial) => {
        const state = get();
        const id = nextDraftTabId();
        const draft = createEmptyDraft(initial);
        const newTab: WorkbenchTab = {
          id,
          kind: 'draft',
          title: draft.title || '临时请求',
          method: draft.method.toUpperCase(),
          isPreview: false,
          isDirty: Boolean(initial?.url),
          activeSubView: 'debug',
          activeRequestTab: draft.bodyMode !== 'none' ? 'body' : 'params',
          activeResponseTab: 'body',
        };
        const nextTabs = [...state.tabs, newTab];
        const nextDrafts = { ...state.drafts, [id]: draft };
        const nextSnapshots = { ...state.snapshots, [id]: createEmptyDraft() };
        const nextRuntime = { ...state.runtime, [id]: createEmptyRuntime() };
        const trimmed = trimTabs(nextTabs, nextDrafts, nextSnapshots, nextRuntime);
        set({
          tabs: trimmed.tabs,
          activeTabId: id,
          drafts: trimmed.drafts,
          snapshots: trimmed.snapshots,
          runtime: trimmed.runtime,
        });
        return id;
      },

      pinTab: (tabId) => {
        set((state) => ({
          tabs: state.tabs.map((t) =>
            t.id === tabId ? { ...t, isPreview: false } : t
          ),
        }));
      },

      setActiveTab: (tabId) => {
        set((state) =>
          state.tabs.some((t) => t.id === tabId) ? { activeTabId: tabId } : state
        );
      },

      closeTab: (tabId) => {
        set((state) => {
          const idx = state.tabs.findIndex((t) => t.id === tabId);
          if (idx < 0) return state;
          const nextTabs = state.tabs.filter((t) => t.id !== tabId);
          const nextDrafts = { ...state.drafts };
          const nextSnapshots = { ...state.snapshots };
          const nextRuntime = { ...state.runtime };
          delete nextDrafts[tabId];
          delete nextSnapshots[tabId];
          nextRuntime[tabId]?.abortController?.abort();
          delete nextRuntime[tabId];

          let nextActive = state.activeTabId;
          if (state.activeTabId === tabId) {
            const fallback = nextTabs[idx] ?? nextTabs[idx - 1] ?? null;
            nextActive = fallback?.id ?? null;
          }
          return {
            tabs: nextTabs,
            activeTabId: nextActive,
            drafts: nextDrafts,
            snapshots: nextSnapshots,
            runtime: nextRuntime,
          };
        });
      },

      closeOtherTabs: (tabId) => {
        set((state) => {
          const target = state.tabs.find((t) => t.id === tabId);
          if (!target) return state;
          const nextRuntime: Record<string, TabRuntimeState> = {};
          for (const tab of state.tabs) {
            if (tab.id !== tabId) {
              state.runtime[tab.id]?.abortController?.abort();
            } else if (state.runtime[tab.id]) {
              nextRuntime[tab.id] = state.runtime[tab.id];
            }
          }
          return {
            tabs: [target],
            activeTabId: target.id,
            drafts: state.drafts[tabId] ? { [tabId]: state.drafts[tabId] } : {},
            snapshots: state.snapshots[tabId] ? { [tabId]: state.snapshots[tabId] } : {},
            runtime: nextRuntime,
          };
        });
      },

      closeAllTabs: () => {
        const state = get();
        for (const runtime of Object.values(state.runtime)) {
          runtime.abortController?.abort();
        }
        set({
          tabs: [],
          activeTabId: null,
          drafts: {},
          snapshots: {},
          runtime: {},
        });
      },

      updateDraft: (tabId, patch) => {
        set((state) => {
          const current = state.drafts[tabId];
          if (!current) return state;
          const nextDraft =
            typeof patch === 'function' ? patch(current) : { ...current, ...patch };
          const snapshot = state.snapshots[tabId];
          const isDirty = snapshot ? !isDraftEqual(nextDraft, snapshot) : true;
          return {
            drafts: { ...state.drafts, [tabId]: nextDraft },
            tabs: state.tabs.map((tab) =>
              tab.id === tabId
                ? {
                    ...tab,
                    title: nextDraft.title || tab.title,
                    method: (nextDraft.method || tab.method).toUpperCase(),
                    isDirty,
                    // 开始编辑时自动固定预览态标签
                    isPreview: isDirty ? false : tab.isPreview,
                  }
                : tab
            ),
          };
        });
      },

      applySavedCaseTitle: (caseId, title) => {
        let overwroteUnsavedTitle = false;
        set((state) => {
          const tab = state.tabs.find((t) => t.id === caseId);
          if (!tab) return state;
          const draft = state.drafts[caseId];
          const snapshot = state.snapshots[caseId];
          overwroteUnsavedTitle =
            Boolean(draft && snapshot) &&
            draft!.title !== snapshot!.title &&
            draft!.title !== title;
          const nextDraft = draft ? { ...draft, title } : draft;
          const nextSnapshot = snapshot ? { ...snapshot, title } : snapshot;
          // 重命名已落库：快照标题即新标题；是否仍有未保存修改以其余字段的真实差异为准
          const isDirty =
            nextDraft && nextSnapshot ? !isDraftEqual(nextDraft, nextSnapshot) : tab.isDirty;
          return {
            tabs: state.tabs.map((t) => (t.id === caseId ? { ...t, title, isDirty } : t)),
            drafts: nextDraft ? { ...state.drafts, [caseId]: nextDraft } : state.drafts,
            snapshots: nextSnapshot ? { ...state.snapshots, [caseId]: nextSnapshot } : state.snapshots,
          };
        });
        return overwroteUnsavedTitle;
      },

      hydrateCaseDraft: (caseId, testCase) => {
        set((state) => {
          const tab = state.tabs.find((t) => t.id === caseId);
          if (!tab || tab.isDirty) return state;
          const draft = testCaseToDraft(testCase);
          return {
            drafts: { ...state.drafts, [caseId]: draft },
            snapshots: { ...state.snapshots, [caseId]: draft },
            tabs: state.tabs.map((t) =>
              t.id === caseId
                ? {
                    ...t,
                    title: testCase.title || t.title,
                    method: (testCase.method || t.method).toUpperCase(),
                    updatedAt: testCase.updated_at,
                  }
                : t
            ),
          };
        });
      },

      markTabSaved: (tabId, savedCase) => {
        const state = get();
        const tab = state.tabs.find((t) => t.id === tabId);
        if (!tab) return tabId;
        const freshDraft = testCaseToDraft(savedCase);
        const newId = savedCase.id;

        const nextDrafts = { ...state.drafts };
        const nextSnapshots = { ...state.snapshots };
        const nextRuntime = { ...state.runtime };

        if (newId !== tabId) {
          delete nextDrafts[tabId];
          delete nextSnapshots[tabId];
          nextRuntime[newId] = nextRuntime[tabId] ?? createEmptyRuntime();
          delete nextRuntime[tabId];
        }
        nextDrafts[newId] = freshDraft;
        nextSnapshots[newId] = freshDraft;

        const nextTabs = state.tabs
          .filter((t) => t.id === tabId || t.id !== newId)
          .map((t) =>
            t.id === tabId
              ? {
                  ...t,
                  id: newId,
                  kind: 'case' as const,
                  caseId: newId,
                  title: savedCase.title || freshDraft.title,
                  method: (savedCase.method || freshDraft.method).toUpperCase(),
                  isPreview: false,
                  isDirty: false,
                  updatedAt: savedCase.updated_at,
                }
              : t
          );

        set({
          tabs: nextTabs,
          activeTabId: state.activeTabId === tabId ? newId : state.activeTabId,
          drafts: nextDrafts,
          snapshots: nextSnapshots,
          runtime: nextRuntime,
        });
        return newId;
      },

      setSubView: (tabId, view) => {
        set((state) => ({
          tabs: state.tabs.map((t) =>
            t.id === tabId ? { ...t, activeSubView: view } : t
          ),
        }));
      },

      setTabSection: (tabId, kind, key) => {
        set((state) => ({
          tabs: state.tabs.map((t) =>
            t.id === tabId
              ? kind === 'request'
                ? { ...t, activeRequestTab: key as RequestTabSection }
                : { ...t, activeResponseTab: key as ResponseTabSection }
              : t
          ),
        }));
      },

      setRuntime: (tabId, patch) => {
        set((state) => {
          const prev = state.runtime[tabId] ?? createEmptyRuntime();
          const next = typeof patch === 'function' ? patch(prev) : { ...prev, ...patch };
          return {
            runtime: { ...state.runtime, [tabId]: next },
          };
        });
      },

      toggleSplitDirection: () => {
        set((state) => ({
          splitDirection: state.splitDirection === 'vertical' ? 'horizontal' : 'vertical',
        }));
      },

      setSplitDirection: (dir) => set({ splitDirection: dir }),
      setSidebarMode: (mode) => set({ sidebarMode: mode }),
      toggleSidebar: () => set((state) => ({ sidebarCollapsed: !state.sidebarCollapsed })),
      setSidebarCollapsed: (collapsed) => set({ sidebarCollapsed: collapsed }),
      setUtilityPanel: (key) =>
        set((state) => ({
          utilityPanel: state.utilityPanel === key ? null : key,
        })),
      setTitleEditOwner: (owner) => set({ titleEditOwner: owner }),

      setSessionCookies: (cookies) => set({ sessionCookies: cookies }),

      mergeSessionCookies: (incoming) =>
        set((state) => {
          if (!incoming || incoming.length === 0) return state;
          const map = new Map<string, SessionCookieItem>();
          for (const c of state.sessionCookies) {
            if (c.name) map.set(c.name, c);
          }
          for (const c of incoming) {
            if (c.name) map.set(c.name, c);
          }
          return { sessionCookies: Array.from(map.values()) };
        }),

      removeSessionCookie: (name) =>
        set((state) => ({
          sessionCookies: state.sessionCookies.filter((c) => c.name !== name),
        })),

      clearSessionCookies: () => set({ sessionCookies: [] }),

      resetAll: () => {
        const state = get();
        for (const r of Object.values(state.runtime)) {
          r.abortController?.abort();
        }
        set({
          tabs: [],
          activeTabId: null,
          drafts: {},
          snapshots: {},
          runtime: {},
          sessionCookies: [],
          splitDirection: 'horizontal',
          sidebarMode: 'tree',
          sidebarCollapsed: false,
          utilityPanel: null,
          titleEditOwner: null,
        });
      },
    }),
    {
      name: WORKBENCH_STORAGE_KEY,
      storage: createJSONStorage(() => safeStorage),
      partialize: (state) => {
        const persistedDrafts: Record<string, RequestDraft> = {};
        for (const [id, draft] of Object.entries(state.drafts)) {
          const stripped = stripDraftForPersist(draft);
          try {
            if (JSON.stringify(stripped).length <= MAX_PERSISTED_DRAFT_BYTES) {
              persistedDrafts[id] = stripped;
            }
          } catch {
            // 忽略异常草稿
          }
        }
        return {
          tabs: state.tabs.slice(0, MAX_OPEN_TABS),
          activeTabId: state.activeTabId,
          drafts: persistedDrafts,
          splitDirection: state.splitDirection,
          sidebarMode: state.sidebarMode,
          sidebarCollapsed: state.sidebarCollapsed,
          utilityPanel: state.utilityPanel,
        };
      },
      onRehydrateStorage: () => (state) => {
        if (!state) return;
        // 恢复后把草稿同步作基线快照，避免刚打开就误标脏
        const validIds = new Set(state.tabs.map((t) => t.id));
        const cleanTabs = state.tabs.filter((t) => Boolean(state.drafts[t.id]));
        const cleanDrafts: Record<string, RequestDraft> = {};
        const cleanSnapshots: Record<string, RequestDraft> = {};
        for (const tab of cleanTabs) {
          if (validIds.has(tab.id) && state.drafts[tab.id]) {
            const normalized: RequestDraft = {
              ...state.drafts[tab.id],
              pageVariables: Array.isArray(state.drafts[tab.id].pageVariables)
                ? state.drafts[tab.id].pageVariables
                : [],
            };
            cleanDrafts[tab.id] = normalized;
            cleanSnapshots[tab.id] = normalized;
          }
        }
        state.tabs = cleanTabs;
        state.drafts = cleanDrafts;
        state.snapshots = cleanSnapshots;
        state.runtime = {};
        state.sessionCookies = [];
        if (state.activeTabId && !cleanDrafts[state.activeTabId]) {
          state.activeTabId = cleanTabs[0]?.id ?? null;
        }
      },
    }
  )
);
