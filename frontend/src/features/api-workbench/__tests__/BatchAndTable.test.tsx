import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import type { TestCase } from '../../../types';
import WorkbenchTopBar from '../components/WorkbenchTopBar';
import ApiTableView from '../components/table/ApiTableView';
import BatchExecuteModal from '../components/sidebar/BatchExecuteModal';

const { batchExecuteMock } = vi.hoisted(() => ({
  batchExecuteMock: vi.fn(),
}));

vi.mock('../../../services/api', () => ({
  projectApi: {
    create: vi.fn().mockResolvedValue({ data: { id: 'p-new', name: '新项目' } }),
  },
  testCaseApi: {
    batchExecute: (...args: unknown[]) => batchExecuteMock(...args),
    batchMove: vi.fn().mockResolvedValue({ data: {} }),
    batchDelete: vi.fn().mockResolvedValue({ data: {} }),
    copy: vi.fn().mockResolvedValue({ data: {} }),
    delete: vi.fn().mockResolvedValue({ data: {} }),
    downloadDoc: vi.fn().mockResolvedValue(undefined),
  },
}));

const cases: TestCase[] = [
  {
    id: 'c-pass',
    title: '通过接口',
    method: 'GET',
    url: '/api/ok',
    group_path: '模块A',
    color_tag: 'green',
    markers: [],
    headers: {},
    params: {},
    extract_rules: [],
    retry_count: 0,
    retry_interval: 1,
    timeout: 60,
    is_active: true,
    sort_order: 0,
    created_at: '',
    updated_at: '',
  },
  {
    id: 'c-fail',
    title: '失败接口',
    method: 'POST',
    url: '/api/fail',
    group_path: '模块A',
    color_tag: null,
    markers: [],
    headers: {},
    params: {},
    extract_rules: [],
    retry_count: 0,
    retry_interval: 1,
    timeout: 60,
    is_active: true,
    sort_order: 1,
    created_at: '',
    updated_at: '',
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

describe('M6-A topbar, table view, and batch execute drill-down', () => {
  it('renders status chips, utility buttons, and switches filter on click', () => {
    const onStatusFilterChange = vi.fn();
    const onSelectUtilityPanel = vi.fn();
    wrap(
      <WorkbenchTopBar
        viewMode="workbench"
        onViewModeChange={vi.fn()}
        statusCounts={{ all: 2, passed: 1, failed: 1, error: 0, skipped: 0, resolved: 0, none: 0 }}
        statusFilter={null}
        onStatusFilterChange={onStatusFilterChange}
        totalCount={2}
        onNewCase={vi.fn()}
        onOpenBatchExecute={vi.fn()}
        onImportCurl={vi.fn()}
        utilityPanel={null}
        onSelectUtilityPanel={onSelectUtilityPanel}
      />
    );

    expect(screen.getByTestId('wb-topbar')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('wb-status-chip-failed'));
    expect(onStatusFilterChange).toHaveBeenCalledWith('failed');

    fireEvent.click(screen.getByTestId('wb-rail-btn-variables'));
    fireEvent.click(screen.getByTestId('wb-rail-btn-code'));
    fireEvent.click(screen.getByTestId('wb-rail-btn-ai'));
    expect(onSelectUtilityPanel).toHaveBeenNthCalledWith(1, 'variables');
    expect(onSelectUtilityPanel).toHaveBeenNthCalledWith(2, 'code');
    expect(onSelectUtilityPanel).toHaveBeenNthCalledWith(3, 'ai');
  });

  it('renders table view and opens selected case tab', () => {
    const onOpenCase = vi.fn();
    wrap(
      <ApiTableView
        projectId="p1"
        projects={[{ id: 'p1', name: '项目一', created_at: '', updated_at: '' }]}
        cases={cases}
        statuses={{
          'c-fail': { status: 'failed', statusCode: 500, duration: 0.25, executedAt: '' },
        }}
        allGroupPaths={['模块A']}
        loading={false}
        statusFilter={null}
        groupFilter="__all__"
        onGroupFilterChange={vi.fn()}
        onOpenCase={onOpenCase}
        onBatchExecuteSelected={vi.fn()}
      />
    );

    expect(screen.getByTestId('wb-table-view')).toBeInTheDocument();
    fireEvent.click(screen.getByText('失败接口'));
    expect(onOpenCase).toHaveBeenCalledWith(expect.objectContaining({ id: 'c-fail' }));
  });

  it('supports selecting only failed cases and drilling into single execution detail', async () => {
    batchExecuteMock.mockResolvedValue({
      data: {
        total: 1,
        passed: 0,
        failed: 1,
        error: 0,
        results: [
          {
            test_case_id: 'c-fail',
            title: '失败接口',
            status: 'failed',
            duration: 0.3,
            error_message: '状态码不匹配',
            response: {
              status_code: 500,
              headers: {},
              body: { error: 'boom' },
              elapsed: 0.3,
              text: '',
            },
            assertion_results: [],
            extracted_variables: [],
          },
        ],
      },
    });

    wrap(
      <BatchExecuteModal
        open
        onClose={vi.fn()}
        projectId="p1"
        environmentId="e1"
        cases={cases}
        statuses={{
          'c-fail': { status: 'failed', statusCode: 500, duration: 0.3, executedAt: '' },
        }}
        allGroupPaths={['模块A']}
      />
    );

    fireEvent.click(screen.getByTestId('wb-batch-select-failed'));
    fireEvent.click(screen.getByTestId('wb-batch-modal-run-btn'));

    await waitFor(() => {
      expect(batchExecuteMock).toHaveBeenCalledWith(['c-fail'], 'e1');
    });

    const detailBtn = await screen.findByTestId('wb-batch-detail-btn-c-fail');
    fireEvent.click(detailBtn);
    expect(await screen.findByText(/执行详情 · 失败接口/)).toBeInTheDocument();
  });
});
