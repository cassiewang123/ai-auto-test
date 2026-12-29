/** 新版 API 工作台入口页：接入三栏可调分屏、多 Tab 与 URL 深链参数。 */
import { useContext, useEffect, useRef, useState } from 'react';
import {
  QueryClient,
  QueryClientContext,
  QueryClientProvider,
} from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { testCaseApi } from '../services/api';
import { useWorkspace } from '../contexts/WorkspaceContext';
import ApiWorkbenchLayout from '../features/api-workbench/ApiWorkbenchLayout';
import { useWorkbenchStore } from '../features/api-workbench/store/useWorkbenchStore';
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
  const { selectedProjectId } = useWorkspace();
  const openCaseTab = useWorkbenchStore((s) => s.openCaseTab);
  const openNewDraftTab = useWorkbenchStore((s) => s.openNewDraftTab);
  const handledParamRef = useRef<string>('');
  const [caseCount, setCaseCount] = useState(0);
  const [groupCount, setGroupCount] = useState(0);

  // 拉取概览统计供空态欢迎页展示（M2 会切换为 Query 驱动目录树）
  useEffect(() => {
    let active = true;
    testCaseApi
      .list({
        page: 1,
        page_size: 200,
        project_id: selectedProjectId || undefined,
      })
      .then((res) => {
        if (!active) return;
        const list = res.data || [];
        setCaseCount(res.total ?? list.length);
        const groups = new Set(
          list.map((c) => (c.group_path || '').trim()).filter(Boolean)
        );
        setGroupCount(groups.size);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [selectedProjectId]);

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

  return (
    <ApiWorkbenchLayout caseCount={caseCount} groupCount={groupCount} />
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
