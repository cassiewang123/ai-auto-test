/** 新版 API 工作台入口页：接入三栏可调分屏、多 Tab、虚拟目录树与 URL 深链参数。 */
import { useContext, useEffect, useMemo, useRef, useState } from 'react';
import {
  QueryClient,
  QueryClientContext,
  QueryClientProvider,
} from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import type { InputRef } from 'antd';
import { testCaseApi, type CallHistoryRecord } from '../services/api';
import { useWorkspace } from '../contexts/WorkspaceContext';
import CurlImportModal from '../components/quick-test/CurlImportModal';
import { mapParsedCurlToCaseForm } from '../utils/caseRequestBody';
import { normalizeGroupPath } from '../utils/apiModules';
import ApiWorkbenchLayout from '../features/api-workbench/ApiWorkbenchLayout';
import WorkbenchSidebar from '../features/api-workbench/components/sidebar/WorkbenchSidebar';
import {
  useApiGroupsQuery,
  useLatestStatusesQuery,
  useProjectCasesQuery,
} from '../features/api-workbench/hooks/useApiTreeQuery';
import { useWorkbenchStore } from '../features/api-workbench/store/useWorkbenchStore';
import {
  createKeyValueDraftRow,
  testCaseToDraft,
} from '../features/api-workbench/utils/draftMapper';
import type { WorkbenchSubView } from '../features/api-workbench/store/types';

const VALID_SUB_VIEWS = new Set<WorkbenchSubView>([
  'debug',
  'doc',
  'cases',
  'mock',
  'history',
]);

function ApiWorkbenchInner() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { selectedProjectId, selectedEnvironmentId } = useWorkspace();
  const openCaseTab = useWorkbenchStore((s) => s.openCaseTab);
  const openNewDraftTab = useWorkbenchStore((s) => s.openNewDraftTab);
  const setRuntime = useWorkbenchStore((s) => s.setRuntime);
  const handledParamRef = useRef<string>('');
  const searchInputRef = useRef<InputRef | null>(null);
  const [curlModalOpen, setCurlModalOpen] = useState(false);

  const casesQuery = useProjectCasesQuery(selectedProjectId);
  const groupsQuery = useApiGroupsQuery(selectedProjectId);
  const statusesQuery = useLatestStatusesQuery(selectedProjectId);

  const cases = casesQuery.data ?? [];
  const groups = groupsQuery.data ?? [];
  const statuses = statusesQuery.data ?? {};

  const groupCount = useMemo(() => {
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
    return set.size;
  }, [cases, groups]);

  // 深链兼容：?caseId=xxx&view=debug 或 ?newDraft=1
  useEffect(() => {
    const caseId = searchParams.get('caseId');
    const viewParam = searchParams.get('view') as WorkbenchSubView | null;
    const newDraft = searchParams.get('newDraft');
    const token = `${caseId ?? ''}|${viewParam ?? ''}|${newDraft ?? ''}`;
    if (!caseId && newDraft !== '1') return;
    if (handledParamRef.current === token) return;
    handledParamRef.current = token;

    if (newDraft === '1') {
      openNewDraftTab({ title: '临时请求', method: 'GET', url: '' });
      const next = new URLSearchParams(searchParams);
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

  return (
    <>
      <ApiWorkbenchLayout
        caseCount={cases.length}
        groupCount={groupCount}
        onNewCase={() => openNewDraftTab({ title: '新建接口', method: 'GET', url: '' })}
        onImportCurl={() => setCurlModalOpen(true)}
        sidebarNode={
          <WorkbenchSidebar
            projectId={selectedProjectId}
            environmentId={selectedEnvironmentId}
            cases={cases}
            groups={groups}
            statuses={statuses}
            loading={casesQuery.isFetching || groupsQuery.isFetching}
            searchInputRef={searchInputRef}
            onNewCase={(gp = '') =>
              openNewDraftTab({
                title: '新建接口',
                method: 'GET',
                url: '',
                group_path: gp,
              })
            }
            onImportCurl={() => setCurlModalOpen(true)}
            onReplayHistory={handleReplayHistory}
          />
        }
      />
      <CurlImportModal
        open={curlModalOpen}
        onCancel={() => setCurlModalOpen(false)}
        onImport={(parsed) => {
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
          openNewDraftTab(draft);
          setCurlModalOpen(false);
        }}
      />
    </>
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
