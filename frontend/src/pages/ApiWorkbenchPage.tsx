/** 新版 API 工作台入口页：接入三栏可调分屏、多 Tab、虚拟目录树、请求构建与快捷键。 */
import { Suspense, lazy, useContext, useEffect, useMemo, useRef, useState } from 'react';
import {
  QueryClient,
  QueryClientContext,
  QueryClientProvider,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { ConfigProvider, Spin, message, type InputRef } from 'antd';
import { historyApi, testCaseApi, type CallHistoryRecord } from '../services/api';
import { useWorkspace } from '../contexts/WorkspaceContext';
import {
  VARIABLE_SOURCE_LABEL,
  useQuickTestVariables,
} from '../components/quick-test/useQuickTestVariables';
import CurlImportModal from '../components/quick-test/CurlImportModal';
import { mapParsedCurlToCaseForm } from '../utils/caseRequestBody';
import { normalizeGroupPath } from '../utils/apiModules';
import ApiWorkbenchLayout from '../features/api-workbench/ApiWorkbenchLayout';
import WorkbenchTopBar, {
  type WorkspaceViewMode,
} from '../features/api-workbench/components/WorkbenchTopBar';
import ApiTableView from '../features/api-workbench/components/table/ApiTableView';
import BatchExecuteModal from '../features/api-workbench/components/sidebar/BatchExecuteModal';
import BatchGenerateCasesModal from '../features/api-workbench/components/sidebar/BatchGenerateCasesModal';
import WorkbenchSidebar from '../features/api-workbench/components/sidebar/WorkbenchSidebar';
import { computeStatusCounts } from '../features/api-workbench/utils/caseStatus';
import { workbenchQueryKeys } from '../features/api-workbench/hooks/useApiTreeQuery';
import RequestPane from '../features/api-workbench/components/request/RequestPane';
import ResponsePane from '../features/api-workbench/components/response/ResponsePane';
import UtilityRail from '../features/api-workbench/components/utility/UtilityRail';
import ApiDocView from '../features/api-workbench/components/subviews/ApiDocView';
import ApiLinkedCasesView from '../features/api-workbench/components/subviews/ApiLinkedCasesView';
import ApiMockView from '../features/api-workbench/components/subviews/ApiMockView';
import ApiChangeLogView from '../features/api-workbench/components/subviews/ApiChangeLogView';
import {
  buildAssertionFromNode,
  buildExtractRuleFromNode,
} from '../features/api-workbench/utils/jsonPathPicker';
import {
  useApiGroupsQuery,
  useLatestStatusesQuery,
  useProjectCasesQuery,
} from '../features/api-workbench/hooks/useApiTreeQuery';
import { useCaseDetailQuery } from '../features/api-workbench/hooks/useCaseDetailQuery';
import { useExecuteRequest } from '../features/api-workbench/hooks/useExecuteRequest';
import { useSaveCase } from '../features/api-workbench/hooks/useSaveCase';
import { useWorkbenchShortcuts } from '../features/api-workbench/hooks/useWorkbenchShortcuts';
import {
  createEmptyRuntime,
  useWorkbenchStore,
} from '../features/api-workbench/store/useWorkbenchStore';
import {
  createKeyValueDraftRow,
  testCaseToDraft,
} from '../features/api-workbench/utils/draftMapper';
import type {
  RequestDraft,
  VariableMapEntry,
  WorkbenchSubView,
} from '../features/api-workbench/store/types';

const LazyImportPage = lazy(() => import('./ImportPage'));
const LazyApiCaseManagementPage = lazy(() => import('./ApiCaseManagementPage'));

const VALID_SUB_VIEWS = new Set<WorkbenchSubView>([
  'debug',
  'doc',
  'cases',
  'mock',
  'history',
]);

function ApiWorkbenchInner() {
  const [searchParams, setSearchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const {
    projects,
    environments,
    selectedProjectId,
    selectedEnvironmentId,
    setSelectedProjectId,
    refreshProjects,
  } = useWorkspace();
  const selectedEnvironment = useMemo(
    () => environments.find((e) => e.id === selectedEnvironmentId) ?? null,
    [environments, selectedEnvironmentId]
  );

  const tabs = useWorkbenchStore((s) => s.tabs);
  const activeTabId = useWorkbenchStore((s) => s.activeTabId);
  const drafts = useWorkbenchStore((s) => s.drafts);
  const runtime = useWorkbenchStore((s) => s.runtime);
  const openCaseTab = useWorkbenchStore((s) => s.openCaseTab);
  const openNewDraftTab = useWorkbenchStore((s) => s.openNewDraftTab);
  const updateDraft = useWorkbenchStore((s) => s.updateDraft);
  const setTabSection = useWorkbenchStore((s) => s.setTabSection);
  const setRuntime = useWorkbenchStore((s) => s.setRuntime);
  const toggleSplitDirection = useWorkbenchStore((s) => s.toggleSplitDirection);
  const setSidebarCollapsed = useWorkbenchStore((s) => s.setSidebarCollapsed);
  const utilityPanel = useWorkbenchStore((s) => s.utilityPanel);
  const setUtilityPanel = useWorkbenchStore((s) => s.setUtilityPanel);
  const sessionCookies = useWorkbenchStore((s) => s.sessionCookies);
  const mergeSessionCookies = useWorkbenchStore((s) => s.mergeSessionCookies);
  const removeSessionCookie = useWorkbenchStore((s) => s.removeSessionCookie);
  const clearSessionCookies = useWorkbenchStore((s) => s.clearSessionCookies);

  const activeTab = useMemo(
    () => tabs.find((t) => t.id === activeTabId) ?? null,
    [tabs, activeTabId]
  );

  const handledParamRef = useRef<string>('');
  const searchInputRef = useRef<InputRef | null>(null);
  const [curlModalState, setCurlModalState] = useState<{
    open: boolean;
    targetTabId: string | null;
  }>({ open: false, targetTabId: null });
  const [workspaceViewMode, setWorkspaceViewMode] = useState<WorkspaceViewMode>('workbench');
  const [globalStatusFilter, setGlobalStatusFilter] = useState<string | null>(null);
  const [tableGroupFilter, setTableGroupFilter] = useState<string>('__all__');
  const [batchModalState, setBatchModalState] = useState<{
    open: boolean;
    initialIds?: string[];
  }>({ open: false });
  const [batchGenModalState, setBatchGenModalState] = useState<{
    open: boolean;
    initialIds?: string[];
  }>({ open: false });
  const [casesRefreshToken, setCasesRefreshToken] = useState(0);

  const casesQuery = useProjectCasesQuery(selectedProjectId);
  const groupsQuery = useApiGroupsQuery(selectedProjectId);
  const statusesQuery = useLatestStatusesQuery(selectedProjectId);
  const recentHistoryQuery = useQuery({
    queryKey: workbenchQueryKeys.history(selectedProjectId),
    queryFn: async () => {
      const res = await historyApi.list({
        page: 1,
        page_size: 20,
        project_id: selectedProjectId || undefined,
      });
      return Array.isArray(res?.data) ? res.data : [];
    },
  });
  useCaseDetailQuery(activeTab?.kind === 'case' ? activeTab.caseId : null);

  const { executeTab, cancelTab } = useExecuteRequest({
    projectId: selectedProjectId,
    environmentId: selectedEnvironmentId,
  });
  const { saveTab, saving } = useSaveCase(selectedProjectId);

  const activePageVariablesText = useMemo(() => {
    const activeDraft = activeTab ? drafts[activeTab.id] : null;
    if (!activeDraft?.pageVariables?.length) return '{}';
    const obj: Record<string, string> = {};
    for (const row of activeDraft.pageVariables) {
      if (!row.enabled) continue;
      const k = row.key.trim();
      if (k) obj[k] = row.value;
    }
    return JSON.stringify(obj);
  }, [activeTab, drafts]);

  const varsResult = useQuickTestVariables({
    environment: selectedEnvironment,
    pageVariablesText: activePageVariablesText,
    projectId: selectedProjectId,
  });

  const variableMap = useMemo<Record<string, VariableMapEntry>>(() => {
    const map: Record<string, VariableMapEntry> = {};
    for (const entry of varsResult.entries) {
      if (entry.overridden) continue;
      map[entry.name] = {
        value: entry.value,
        sourceLabel: VARIABLE_SOURCE_LABEL[entry.source],
        referenceable: entry.referenceable,
        note: entry.note,
      };
    }
    return map;
  }, [varsResult.entries]);

  const cases = useMemo(() => casesQuery.data ?? [], [casesQuery.data]);
  const groups = useMemo(() => groupsQuery.data ?? [], [groupsQuery.data]);
  const statuses = useMemo(() => statusesQuery.data ?? {}, [statusesQuery.data]);
  const statusCounts = useMemo(
    () => computeStatusCounts(cases, statuses),
    [cases, statuses]
  );

  const allGroupPaths = useMemo(() => {
    const set = new Set<string>();
    groups.forEach((g) => {
      const p = normalizeGroupPath(
        g.path || [g.parent_path, g.name].filter(Boolean).join('/')
      );
      if (p) set.add(p);
    });
    cases.forEach((c) => {
      const p = normalizeGroupPath(c.group_path);
      if (p) set.add(p);
    });
    return Array.from(set);
  }, [cases, groups]);

  useWorkbenchShortcuts({
    onSend: () => {
      if (activeTab && activeTab.activeSubView === 'debug') {
        void executeTab(activeTab.id);
      }
    },
    onSave: () => {
      if (activeTab) {
        void saveTab(activeTab.id);
      }
    },
    onSearch: () => {
      setSidebarCollapsed(false);
      window.setTimeout(() => searchInputRef.current?.focus(), 50);
    },
    onToggleSplit: () => toggleSplitDirection(),
  });

  // 深链兼容：?mode=import|table|cases 或 ?caseId=xxx&view=debug 或 ?newDraft=1
  useEffect(() => {
    const modeParam = searchParams.get('mode');
    const caseId = searchParams.get('caseId');
    const viewParam = searchParams.get('view') as WorkbenchSubView | null;
    const newDraft = searchParams.get('newDraft');
    const token = `${modeParam ?? ''}|${caseId ?? ''}|${viewParam ?? ''}|${newDraft ?? ''}`;
    if (
      modeParam !== 'import' &&
      modeParam !== 'table' &&
      modeParam !== 'cases' &&
      !caseId &&
      newDraft !== '1'
    ) {
      return;
    }
    if (handledParamRef.current === token) return;
    handledParamRef.current = token;

    if (modeParam === 'import' || modeParam === 'table' || modeParam === 'cases') {
      setWorkspaceViewMode(modeParam);
      if (!caseId && newDraft !== '1') {
        const next = new URLSearchParams(searchParams);
        next.delete('mode');
        setSearchParams(next, { replace: true });
        return;
      }
    }

    if (newDraft === '1') {
      openNewDraftTab({ title: '临时请求', method: 'GET', url: '' });
      const next = new URLSearchParams(searchParams);
      next.delete('mode');
      next.delete('newDraft');
      setSearchParams(next, { replace: true });
      return;
    }

    if (caseId) {
      const subView =
        viewParam && VALID_SUB_VIEWS.has(viewParam) ? viewParam : 'debug';
      testCaseApi
        .get(caseId)
        .then((res) => {
          if (res.data) {
            openCaseTab(res.data, { preview: false, subView });
          }
        })
        .catch(() => undefined)
        .finally(() => {
          const next = new URLSearchParams(searchParams);
          next.delete('mode');
          next.delete('caseId');
          next.delete('view');
          setSearchParams(next, { replace: true });
        });
    }
  }, [openCaseTab, openNewDraftTab, searchParams, setSearchParams]);

  function handleReplayHistory(record: CallHistoryRecord) {
    const headers = Object.entries(record.headers ?? {}).map(([k, v]) =>
      createKeyValueDraftRow(k, String(v ?? ''), true)
    );
    const params = Object.entries(record.params ?? {}).map(([k, v]) =>
      createKeyValueDraftRow(k, String(v ?? ''), true)
    );
    const tabId = openNewDraftTab({
      title: record.title || `回放 ${record.method}`,
      method: (record.method || 'GET').toUpperCase(),
      url: record.url || '',
      headers,
      params,
      bodyMode: record.body !== undefined && record.body !== null ? 'raw' : 'none',
      rawLanguage: typeof record.body === 'string' ? 'text' : 'json',
      body:
        record.body === undefined || record.body === null
          ? ''
          : typeof record.body === 'string'
            ? record.body
            : JSON.stringify(record.body, null, 2),
    });
    if (record.status_code !== null || record.response_body !== undefined) {
      setRuntime(tabId, {
        loading: false,
        lastResult: {
          test_case_id: record.test_case_id || '',
          status: record.status || 'passed',
          duration: record.duration || 0,
          request: {
            method: record.method,
            url: record.url,
            headers: record.headers ?? {},
            params: record.params ?? {},
            body: record.body,
          },
          response: {
            status_code: record.status_code ?? 0,
            headers: record.response_headers ?? {},
            body: record.response_body,
            elapsed: record.duration || 0,
            text: record.response_text || '',
          },
          assertion_results: record.assertion_results ?? [],
          extracted_variables: [],
          error_message: record.error_message,
          executed_at: record.executed_at,
        },
      });
    }
  }

  function mapCurlToDraft(parsed: Parameters<typeof mapParsedCurlToCaseForm>[0]): RequestDraft {
    const mapped = mapParsedCurlToCaseForm(parsed);
    const draft = testCaseToDraft({
      id: '',
      title: `cURL ${mapped.method}`,
      method: mapped.method,
      url: mapped.url,
      headers: JSON.parse(mapped.headers || '{}'),
      params: JSON.parse(mapped.params || '{}'),
      body:
        mapped.bodyState.bodyMode === 'raw'
          ? mapped.bodyState.rawLanguage === 'json' && mapped.bodyState.body.trim()
            ? (() => {
                try {
                  return JSON.parse(mapped.bodyState.body);
                } catch {
                  return mapped.bodyState.body;
                }
              })()
            : mapped.bodyState.body
          : mapped.bodyState.bodyMode === 'x-www-form-urlencoded'
            ? JSON.parse(mapped.bodyState.formBody || '{}')
            : null,
      markers: [],
      extract_rules: [],
      retry_count: 0,
      retry_interval: 1,
      timeout: 300,
      is_active: true,
      sort_order: 0,
      created_at: '',
      updated_at: '',
    });
    if (mapped.authState?.authType) {
      draft.auth = { ...draft.auth, ...mapped.authState };
    }
    return draft;
  }

  return (
    <ConfigProvider
      theme={{
        token: {
          colorPrimary: '#18181b',
          colorLink: '#0f766e',
          colorBorder: '#d6dde4',
          colorBorderSecondary: '#e2e8f0',
          borderRadius: 8,
        },
      }}
    >
      <ApiWorkbenchLayout
        caseCount={cases.length}
        groupCount={allGroupPaths.length}
        statusCounts={statusCounts}
        recentHistory={recentHistoryQuery.data ?? []}
        environmentName={selectedEnvironment?.name ?? null}
        activeGroupPath={activeTab ? drafts[activeTab.id]?.group_path : ''}
        workspaceViewMode={workspaceViewMode}
        topBarNode={
          <WorkbenchTopBar
            viewMode={workspaceViewMode}
            onViewModeChange={setWorkspaceViewMode}
            statusCounts={statusCounts}
            statusFilter={globalStatusFilter}
            onStatusFilterChange={setGlobalStatusFilter}
            totalCount={cases.length}
            onNewCase={() => {
              setWorkspaceViewMode('workbench');
              openNewDraftTab({ title: '新建接口', method: 'GET', url: '' });
            }}
            onOpenBatchExecute={() => setBatchModalState({ open: true })}
            onOpenBatchGenerate={() => setBatchGenModalState({ open: true })}
            onImportCurl={() => setCurlModalState({ open: true, targetTabId: null })}
            onOpenImportCenter={() => setWorkspaceViewMode('import')}
            utilityPanel={utilityPanel}
            onSelectUtilityPanel={setUtilityPanel}
            onProjectCreated={(id) => {
              void refreshProjects?.().then(() => setSelectedProjectId(id));
            }}
          />
        }
        importViewNode={
          workspaceViewMode === 'import' ? (
            <Suspense
              fallback={
                <div
                  style={{
                    flex: 1,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    padding: 48,
                  }}
                >
                  <Spin size="large" />
                </div>
              }
            >
              <LazyImportPage
                embedded
                defaultProjectId={selectedProjectId}
                onImportSuccess={() => {
                  void queryClient.invalidateQueries({
                    queryKey: workbenchQueryKeys.all,
                  });
                }}
                onNavigateToWorkbench={() => setWorkspaceViewMode('workbench')}
                onProjectCreated={(id) => {
                  void refreshProjects?.().then(() => setSelectedProjectId(id));
                }}
              />
            </Suspense>
          ) : null
        }
        casesViewNode={
          workspaceViewMode === 'cases' ? (
            <Suspense
              fallback={
                <div
                  style={{
                    flex: 1,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    padding: 48,
                  }}
                >
                  <Spin size="large" />
                </div>
              }
            >
              <LazyApiCaseManagementPage
                embedded
                projectId={selectedProjectId}
                refreshToken={casesRefreshToken}
                onOpenBatchGenerate={() => setBatchGenModalState({ open: true })}
                onLoadToDebug={(record) => {
                  setWorkspaceViewMode('workbench');
                  openNewDraftTab(
                    testCaseToDraft({
                      id: '',
                      title: record.title,
                      method: record.method,
                      url: record.url,
                      headers: (record.headers as Record<string, string>) ?? {},
                      params: (record.params as Record<string, any>) ?? {},
                      body: record.body,
                      markers: [],
                      extract_rules: [],
                      assertions: (record.assertions as any[]) ?? [],
                      retry_count: 0,
                      retry_interval: 1,
                      timeout: 300,
                      is_active: true,
                      sort_order: 0,
                      created_at: '',
                      updated_at: '',
                    })
                  );
                }}
              />
            </Suspense>
          ) : null
        }
        tableViewNode={
          <ApiTableView
            projectId={selectedProjectId}
            projects={projects}
            cases={cases}
            statuses={statuses}
            allGroupPaths={allGroupPaths}
            loading={casesQuery.isFetching}
            statusFilter={globalStatusFilter}
            groupFilter={tableGroupFilter}
            onGroupFilterChange={setTableGroupFilter}
            onOpenCase={(tc) => {
              setWorkspaceViewMode('workbench');
              openCaseTab(tc, { preview: false });
            }}
            onBatchExecuteSelected={(ids) =>
              setBatchModalState({ open: true, initialIds: ids })
            }
            onBatchGenerateSelected={(ids) =>
              setBatchGenModalState({ open: true, initialIds: ids })
            }
          />
        }
        onNewCase={() => openNewDraftTab({ title: '新建接口', method: 'GET', url: '' })}
        onImportCurl={() => setCurlModalState({ open: true, targetTabId: null })}
        onOpenImport={() => setWorkspaceViewMode('import')}
        onOpenFirstCase={() => {
          if (cases[0]) openCaseTab(cases[0], { preview: false });
        }}
        onReplayHistory={handleReplayHistory}
        sidebarNode={
          <WorkbenchSidebar
            projectId={selectedProjectId}
            projects={projects}
            environmentId={selectedEnvironmentId}
            cases={cases}
            groups={groups}
            statuses={statuses}
            loading={casesQuery.isFetching || groupsQuery.isFetching}
            globalStatusFilter={globalStatusFilter}
            searchInputRef={searchInputRef}
            onNewCase={(gp = '') =>
              openNewDraftTab({
                title: '新建接口',
                method: 'GET',
                url: '',
                group_path: gp,
              })
            }
            onImportCurl={() => setCurlModalState({ open: true, targetTabId: null })}
            onOpenImport={() => setWorkspaceViewMode('import')}
            onReplayHistory={handleReplayHistory}
            onViewGroupInTable={(gp) => {
              setTableGroupFilter(gp);
              setWorkspaceViewMode('table');
            }}
            onBatchGenerateCases={(ids) =>
              setBatchGenModalState({ open: true, initialIds: ids })
            }
          />
        }
        requestNode={(tab) => {
          const draft = drafts[tab.id];
          if (!draft) return null;
          const rt = runtime[tab.id] ?? createEmptyRuntime();
          return (
            <RequestPane
              tab={tab}
              draft={draft}
              loading={rt.loading}
              saving={saving}
              environment={selectedEnvironment}
              environments={environments}
              availableCases={cases}
              allGroupPaths={allGroupPaths}
              variableNames={varsResult.names}
              variableMap={variableMap}
              sessionCookies={sessionCookies}
              onAddCookie={(cookie) => mergeSessionCookies([cookie])}
              onRemoveCookie={removeSessionCookie}
              onClearCookies={clearSessionCookies}
              onDraftChange={(patch) => updateDraft(tab.id, patch)}
              onActiveSectionChange={(key) => setTabSection(tab.id, 'request', key)}
              onSend={() => void executeTab(tab.id)}
              onCancel={() => cancelTab(tab.id)}
              onSave={(overrides) => void saveTab(tab.id, overrides)}
              onOpenCurlImport={() =>
                setCurlModalState({ open: true, targetTabId: tab.id })
              }
            />
          );
        }}
        responseNode={(tab) => {
          const draft = drafts[tab.id];
          if (!draft) return null;
          const rt = runtime[tab.id] ?? createEmptyRuntime();
          return (
            <ResponsePane
              tab={tab}
              draft={draft}
              runtime={rt}
              projectId={selectedProjectId}
              onActiveSectionChange={(key) => setTabSection(tab.id, 'response', key)}
              onToggleDiff={() =>
                setRuntime(tab.id, (prev) => ({ ...prev, diffOpen: !prev.diffOpen }))
              }
              onAddAssertion={(path, value) => {
                const rule = buildAssertionFromNode(path, value);
                updateDraft(tab.id, (prev) => ({
                  ...prev,
                  assertions: [...prev.assertions, rule],
                }));
                message.success(`已添加断言：${path} ${rule.operator} ${rule.expected_text}`);
              }}
              onAddExtract={(path) => {
                const rule = buildExtractRuleFromNode(path);
                updateDraft(tab.id, (prev) => ({
                  ...prev,
                  extractRules: [...prev.extractRules, rule],
                }));
                message.success(`已添加提取规则：${rule.name} ← ${path}`);
              }}
            />
          );
        }}
        utilityNode={
          <UtilityRail
            activePanel={utilityPanel}
            onSelectPanel={setUtilityPanel}
            draft={activeTab ? drafts[activeTab.id] ?? null : null}
            result={activeTab ? runtime[activeTab.id]?.lastResult ?? null : null}
            environment={selectedEnvironment}
            variableEntries={varsResult.entries}
            variableMap={variableMap}
            variablesLoading={varsResult.loading}
            onReloadVariables={() => void varsResult.reload()}
            onAppendAssertions={(rows) => {
              if (!activeTab) return;
              updateDraft(activeTab.id, (prev) => ({
                ...prev,
                assertions: [...prev.assertions, ...rows],
              }));
            }}
          />
        }
        subViewNode={(tab, view) => {
          const draft = drafts[tab.id];
          if (!draft || !tab.caseId) return null;
          const rt = runtime[tab.id] ?? createEmptyRuntime();
          if (view === 'doc') {
            return <ApiDocView caseId={tab.caseId} draft={draft} />;
          }
          if (view === 'cases') {
            return (
              <ApiLinkedCasesView
                projectId={selectedProjectId}
                draft={draft}
                onOpenCaseLibrary={() => setWorkspaceViewMode('cases')}
                onCasesChanged={() => setCasesRefreshToken((n) => n + 1)}
                onLoadToDebug={(record) => {
                  openNewDraftTab(
                    testCaseToDraft({
                      id: '',
                      title: record.title,
                      method: record.method,
                      url: record.url,
                      headers: (record.headers as Record<string, string>) ?? {},
                      params: (record.params as Record<string, any>) ?? {},
                      body: record.body,
                      markers: [],
                      extract_rules: [],
                      assertions: (record.assertions as any[]) ?? [],
                      retry_count: 0,
                      retry_interval: 1,
                      timeout: 300,
                      is_active: true,
                      sort_order: 0,
                      created_at: '',
                      updated_at: '',
                    })
                  );
                }}
              />
            );
          }
          if (view === 'mock') {
            return (
              <ApiMockView
                projectId={selectedProjectId}
                draft={draft}
                lastResult={rt.lastResult}
              />
            );
          }
          if (view === 'history') {
            return (
              <ApiChangeLogView
                caseId={tab.caseId}
                onReplayHistory={handleReplayHistory}
              />
            );
          }
          return null;
        }}
      />
      <BatchExecuteModal
        key={batchModalState.open ? (batchModalState.initialIds?.join(',') || 'open') : 'closed'}
        open={batchModalState.open}
        onClose={() => setBatchModalState({ open: false })}
        projectId={selectedProjectId}
        environmentId={selectedEnvironmentId}
        cases={cases}
        statuses={statuses}
        allGroupPaths={allGroupPaths}
        initialSelectedIds={batchModalState.initialIds}
      />
      <BatchGenerateCasesModal
        key={batchGenModalState.open ? (batchGenModalState.initialIds?.join(',') || 'open') : 'closed'}
        open={batchGenModalState.open}
        onClose={() => setBatchGenModalState({ open: false })}
        projectId={selectedProjectId}
        cases={cases}
        allGroupPaths={allGroupPaths}
        initialSelectedIds={batchGenModalState.initialIds}
        onImported={() => {
          void queryClient.invalidateQueries({
            queryKey: ['api-workbench', 'linked-cases'],
          });
          setCasesRefreshToken((n) => n + 1);
        }}
        onOpenCaseLibrary={() => setWorkspaceViewMode('cases')}
      />
      <CurlImportModal
        open={curlModalState.open}
        onCancel={() => setCurlModalState({ open: false, targetTabId: null })}
        onImport={(parsed) => {
          const nextDraft = mapCurlToDraft(parsed);
          if (curlModalState.targetTabId) {
            const current = drafts[curlModalState.targetTabId];
            updateDraft(curlModalState.targetTabId, {
              ...nextDraft,
              title: current?.title || nextDraft.title,
              group_path: current?.group_path || '',
            });
          } else {
            openNewDraftTab(nextDraft);
          }
          setCurlModalState({ open: false, targetTabId: null });
        }}
      />
    </ConfigProvider>
  );
}

export default function ApiWorkbenchPage() {
  const existingClient = useContext(QueryClientContext);
  const [fallbackClient] = useState(
    () =>
      existingClient ??
      new QueryClient({
        defaultOptions: {
          queries: { staleTime: 30_000, retry: 1, refetchOnWindowFocus: false },
        },
      })
  );

  if (existingClient) {
    return <ApiWorkbenchInner />;
  }
  return (
    <QueryClientProvider client={fallbackClient}>
      <ApiWorkbenchInner />
    </QueryClientProvider>
  );
}
