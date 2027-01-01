import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import UiTestSuitesPage from '../pages/UiTestSuitesPage';

const mocks = vi.hoisted(() => ({
  list: vi.fn(),
  listRuns: vi.fn(),
  getRun: vi.fn(),
  run: vi.fn(),
}));

vi.mock('../services/api', () => ({
  uiTestSuiteApi: {
    list: (...args: unknown[]) => mocks.list(...args),
    create: vi.fn(),
    update: vi.fn(),
    delete: vi.fn(),
    run: (...args: unknown[]) => mocks.run(...args),
    listRuns: (...args: unknown[]) => mocks.listRuns(...args),
    getRun: (...args: unknown[]) => mocks.getRun(...args),
  },
  uiTestCaseApi: { list: vi.fn().mockResolvedValue({ data: [], total: 0 }) },
  projectApi: { listAll: vi.fn().mockResolvedValue({ data: [] }) },
}));

function mockMatchMedia() {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
}

describe('P2-16 UI 套件状态口径与加速比字段', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockMatchMedia();
    mocks.list.mockResolvedValue({
      data: [
        {
          id: 's1',
          name: '冒烟套件',
          description: '',
          project_id: null,
          case_ids: ['c1', 'c2'],
          case_count: 2,
          execution_mode: 'parallel',
          max_workers: 2,
          retry_enabled: false,
          is_active: true,
          created_at: '2026-01-01T00:00:00Z',
        },
      ],
      total: 1,
    });
  });

  it('执行记录列表中 completed 展示「全部通过」、failed 展示「存在失败」', async () => {
    mocks.listRuns.mockResolvedValue({
      data: [
        {
          id: 'r-failed',
          suite_id: 's1',
          status: 'failed',
          passed: 1,
          failed: 1,
          total: 2,
          duration: 0.5,
          started_at: '2026-01-01T00:00:00Z',
        },
        {
          id: 'r-ok',
          suite_id: 's1',
          status: 'completed',
          passed: 2,
          failed: 0,
          total: 2,
          duration: 0.4,
          started_at: '2026-01-01T00:00:00Z',
        },
      ],
    });
    render(<UiTestSuitesPage />);
    fireEvent.click(await screen.findByText('执行记录'));
    const modal = await screen.findByText('套件执行记录');
    const container = modal.closest('.ant-modal') as HTMLElement;
    expect(await within(container).findByText('存在失败')).toBeInTheDocument();
    expect(within(container).getByText('全部通过')).toBeInTheDocument();
  });

  it('历史 completed 但 failed>0 的记录也按「存在失败」展示', async () => {
    mocks.listRuns.mockResolvedValue({
      data: [
        {
          id: 'r-legacy',
          suite_id: 's1',
          status: 'completed',
          passed: 1,
          failed: 1,
          total: 2,
          duration: 0.5,
          started_at: '2026-01-01T00:00:00Z',
        },
      ],
    });
    render(<UiTestSuitesPage />);
    fireEvent.click(await screen.findByText('执行记录'));
    expect(await screen.findByText('存在失败')).toBeInTheDocument();
    expect(screen.queryByText('全部通过')).toBeNull();
  });

  it('详情优先使用 serial_estimate_duration 计算加速比', async () => {
    mocks.getRun.mockResolvedValue({
      data: {
        id: 'r1',
        suite_id: 's1',
        status: 'completed',
        passed: 2,
        failed: 0,
        total: 2,
        duration: 1,
        execution_mode: 'parallel',
        max_workers: 2,
        parallel_duration: 99,
        serial_estimate_duration: 2,
        records: [],
        started_at: '2026-01-01T00:00:00Z',
      },
    });
    render(<UiTestSuitesPage />);
    mocks.listRuns.mockResolvedValue({
      data: [
        {
          id: 'r1',
          suite_id: 's1',
          status: 'completed',
          passed: 2,
          failed: 0,
          total: 2,
          duration: 1,
          started_at: '2026-01-01T00:00:00Z',
        },
      ],
    });
    fireEvent.click(await screen.findByText('执行记录'));
    const modal = (await screen.findByText('套件执行记录')).closest('.ant-modal') as HTMLElement;
    fireEvent.click(await within(modal).findByText(/详\s*情/));
    expect(await screen.findByText(/并行加速比/)).toHaveTextContent('2.00x');
    expect(screen.getByText(/并行加速比/)).toHaveTextContent('串行预估 2.00s');
  });
});
