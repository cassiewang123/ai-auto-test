import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { TestCase } from '../../../types';
import { useWorkbenchStore } from '../store/useWorkbenchStore';
import ApiDirectoryTree from '../components/sidebar/ApiDirectoryTree';
import WorkbenchSidebar from '../components/sidebar/WorkbenchSidebar';

vi.mock('../../../services/api', () => ({
  apiGroupApi: {
    list: vi.fn().mockResolvedValue({ groups: [] }),
    create: vi.fn().mockResolvedValue({ data: { id: 'g-new' } }),
    update: vi.fn().mockResolvedValue({ data: {} }),
  },
  testCaseApi: {
    copy: vi.fn(),
    delete: vi.fn(),
    batchMove: vi.fn().mockResolvedValue({ data: {} }),
    batchDelete: vi.fn().mockResolvedValue({ data: {} }),
    batchExecute: vi.fn().mockResolvedValue({
      data: { total: 1, passed: 1, failed: 0, error: 0, results: [] },
    }),
    reorder: vi.fn().mockResolvedValue({ data: {} }),
  },
  historyApi: {
    list: vi.fn().mockResolvedValue({ data: [], total: 0 }),
    get: vi.fn(),
  },
}));

const sampleCases: TestCase[] = [
  {
    id: 'c1',
    title: '创建订单',
    method: 'POST',
    url: '/api/orders',
    group_path: '订单模块',
    markers: [],
    headers: {},
    params: {},
    extract_rules: [],
    retry_count: 0,
    retry_interval: 1,
    timeout: 60,
    is_active: true,
    sort_order: 0,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
  },
  {
    id: 'c2',
    title: '查询用户',
    method: 'GET',
    url: '/api/users',
    group_path: '用户模块',
    markers: [],
    headers: {},
    params: {},
    extract_rules: [],
    retry_count: 0,
    retry_interval: 1,
    timeout: 60,
    is_active: true,
    sort_order: 1,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
  },
];

function wrap(node: React.ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>
  );
}

describe('ApiDirectoryTree & WorkbenchSidebar', () => {
  beforeEach(() => {
    localStorage.clear();
    useWorkbenchStore.getState().resetAll();
  });

  it('renders grouped tree and supports single-click preview vs double-click pin', async () => {
    const onSelect = vi.fn();
    wrap(
      <ApiDirectoryTree
        projectId="p1"
        cases={sampleCases}
        groups={[{ id: 'g1', name: '订单模块', path: '订单模块' }]}
        statuses={{ c1: { status: 'passed', statusCode: 200, duration: 0.1, executedAt: '' } }}
        loading={false}
        searchText=""
        filter={{ methods: [], statuses: [], ungroupedOnly: false }}
        activeCaseId={null}
        checkable={false}
        checkedCaseIds={[]}
        onCheckedChange={vi.fn()}
        onSelectCase={onSelect}
        onNewCaseInGroup={vi.fn()}
        onBatchRunGroup={vi.fn()}
      />
    );

    expect(await screen.findByText('订单模块')).toBeInTheDocument();
    expect(screen.getByText('创建订单')).toBeInTheDocument();

    fireEvent.click(screen.getByText('创建订单'));
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: 'c1' }), true);

    fireEvent.doubleClick(screen.getByTestId('wb-tree-case-c1'));
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: 'c1' }), false);
  });

  it('filters tree items via search input and toggles batch bar', async () => {
    wrap(
      <WorkbenchSidebar
        projectId="p1"
        environmentId="e1"
        cases={sampleCases}
        groups={[]}
        statuses={{}}
        loading={false}
        onNewCase={vi.fn()}
        onImportCurl={vi.fn()}
        onReplayHistory={vi.fn()}
      />
    );

    expect(await screen.findByText('创建订单')).toBeInTheDocument();
    expect(screen.getByText('查询用户')).toBeInTheDocument();

    fireEvent.change(screen.getByTestId('wb-tree-search-input'), {
      target: { value: '订单' },
    });

    await waitFor(() => {
      expect(screen.queryByText('查询用户')).not.toBeInTheDocument();
    });
    expect(screen.getByText('创建订单')).toBeInTheDocument();

    // 切换到批量模式应显示批量操作条
    fireEvent.click(screen.getByText('批量'));
    expect(await screen.findByTestId('wb-batch-bar')).toBeInTheDocument();
  });
});
