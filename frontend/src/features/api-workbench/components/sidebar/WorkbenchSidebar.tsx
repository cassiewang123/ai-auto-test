import { useMemo, useState, type RefObject } from 'react';
import { Button, Segmented, Tooltip, message, type InputRef } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { testCaseApi, type CallHistoryRecord } from '../../../../services/api';
import type { Project, TestCase } from '../../../../types';
import { normalizeGroupPath } from '../../../../utils/apiModules';
import { useWorkbenchStore } from '../../store/useWorkbenchStore';
import type { SidebarMode } from '../../store/types';
import {
  workbenchQueryKeys,
  type ApiGroupItem,
  type LatestCaseStatus,
} from '../../hooks/useApiTreeQuery';
import TreeFilterBar, { type TreeFilterValue } from './TreeFilterBar';
import ApiDirectoryTree from './ApiDirectoryTree';
import SidebarHistoryList from './SidebarHistoryList';
import BatchActionBar from './BatchActionBar';

export interface WorkbenchSidebarProps {
  projectId?: string | null;
  projects?: Project[];
  environmentId?: string | null;
  cases: TestCase[];
  groups: ApiGroupItem[];
  statuses: Record<string, LatestCaseStatus>;
  loading: boolean;
  globalStatusFilter?: string | null;
  searchInputRef?: RefObject<InputRef | null>;
  onNewCase: (groupPath?: string) => void;
  onImportCurl: () => void;
  onOpenImport?: () => void;
  onReplayHistory: (record: CallHistoryRecord) => void;
  onViewGroupInTable?: (groupPath: string) => void;
  onBatchGenerateCases?: (caseIds: string[]) => void;
}

export default function WorkbenchSidebar({
  projectId,
  projects = [],
  environmentId,
  cases,
  groups,
  statuses,
  loading,
  globalStatusFilter = null,
  searchInputRef,
  onNewCase,
  onImportCurl,
  onOpenImport,
  onReplayHistory,
  onViewGroupInTable,
  onBatchGenerateCases,
}: WorkbenchSidebarProps) {
  const queryClient = useQueryClient();
  const sidebarMode = useWorkbenchStore((s) => s.sidebarMode);
  const setSidebarMode = useWorkbenchStore((s) => s.setSidebarMode);
  const activeTabId = useWorkbenchStore((s) => s.activeTabId);
  const openCaseTab = useWorkbenchStore((s) => s.openCaseTab);

  const [searchText, setSearchText] = useState('');
  const [filter, setFilter] = useState<TreeFilterValue>({
    methods: [],
    statuses: [],
    ungroupedOnly: false,
  });
  const [checkedCaseIds, setCheckedCaseIds] = useState<string[]>([]);
  const [newGroupSignal, setNewGroupSignal] = useState(0);
  const [groupBatchResult, setGroupBatchResult] = useState<{
    total: number;
    passed: number;
    failed: number;
    error: number;
    results: any[];
  } | null>(null);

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

  async function handleRefresh() {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.cases(projectId) }),
      queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.groups(projectId) }),
      queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.statuses(projectId) }),
      queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.history(projectId) }),
    ]);
  }

  async function handleBatchRunGroup(caseIds: string[]) {
    try {
      message.loading({ content: `正在批量执行 ${caseIds.length} 条接口...`, key: 'wb-group-run' });
      const res = await testCaseApi.batchExecute(
        caseIds,
        environmentId || undefined
      );
      message.destroy('wb-group-run');
      setGroupBatchResult(res.data);
      await handleRefresh();
    } catch (err: any) {
      message.destroy('wb-group-run');
      message.error(err?.message || '批量执行分组失败');
    }
  }

  return (
    <aside className="wb-sidebar" data-testid="wb-sidebar">
      <div className="wb-sidebar-header">
        <Segmented
          size="small"
          block
          value={sidebarMode}
          onChange={(val) => setSidebarMode(val as SidebarMode)}
          options={[
            { label: '目录', value: 'tree' },
            { label: '历史', value: 'history' },
            { label: '批量', value: 'batch' },
          ]}
          style={{ flex: 1 }}
        />
        <Tooltip title="刷新">
          <Button
            type="text"
            size="small"
            icon={<ReloadOutlined spin={loading} />}
            onClick={() => void handleRefresh()}
            aria-label="刷新目录"
          />
        </Tooltip>
      </div>

      {sidebarMode !== 'history' && (
        <TreeFilterBar
          searchText={searchText}
          onSearchChange={setSearchText}
          filter={filter}
          onFilterChange={setFilter}
          searchInputRef={searchInputRef}
          onNewCase={() => onNewCase('')}
          onNewGroup={() => setNewGroupSignal((n) => n + 1)}
          onImportCurl={onImportCurl}
          onOpenImport={onOpenImport}
        />
      )}

      <div className="wb-sidebar-content">
        {sidebarMode === 'history' ? (
          <SidebarHistoryList projectId={projectId} onReplay={onReplayHistory} />
        ) : (
          <ApiDirectoryTree
            projectId={projectId}
            cases={cases}
            groups={groups}
            statuses={statuses}
            loading={loading}
            searchText={searchText}
            filter={filter}
            activeCaseId={activeTabId}
            checkable={sidebarMode === 'batch'}
            checkedCaseIds={checkedCaseIds}
            onCheckedChange={setCheckedCaseIds}
            onSelectCase={(tc, preview) => openCaseTab(tc, { preview })}
            onNewCaseInGroup={(gp) => onNewCase(gp)}
            onBatchRunGroup={(ids) => void handleBatchRunGroup(ids)}
            onBatchGenerateGroup={onBatchGenerateCases}
            onViewGroupInTable={onViewGroupInTable}
            externalNewGroupSignal={newGroupSignal}
            globalStatusFilter={globalStatusFilter}
          />
        )}
      </div>

      {(sidebarMode === 'batch' || groupBatchResult) && (
        <BatchActionBar
          projectId={projectId}
          projects={projects}
          environmentId={environmentId}
          selectedCaseIds={checkedCaseIds}
          allGroupPaths={allGroupPaths}
          onClearSelection={() => setCheckedCaseIds([])}
          onBatchGenerate={onBatchGenerateCases}
          externalBatchResult={groupBatchResult}
          onCloseExternalBatchResult={() => setGroupBatchResult(null)}
        />
      )}

      <div className="wb-sidebar-footer">
        <span>{cases.length} 个接口</span>
        <span>{allGroupPaths.length} 个分组</span>
      </div>
    </aside>
  );
}
