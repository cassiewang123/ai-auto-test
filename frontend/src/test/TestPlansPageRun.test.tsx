import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import TestPlansPage from '../pages/TestPlansPage';

const mocks = vi.hoisted(() => ({
  list: vi.fn(),
  execute: vi.fn(),
}));

vi.mock('../services/api', () => ({
  testPlanApi: {
    list: mocks.list,
    execute: mocks.execute,
    get: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    delete: vi.fn(),
    addItem: vi.fn(),
    removeItem: vi.fn(),
  },
  testCaseApi: { list: vi.fn().mockResolvedValue({ data: [], total: 0 }) },
  projectApi: { listAll: vi.fn().mockResolvedValue({ data: [] }) },
}));

const plan = {
  id: 'plan-1',
  project_id: 'p1',
  name: '冒烟计划',
  execution_mode: 'parallel',
  marker_filter: 'smoke',
  items: [],
  created_at: '',
  updated_at: '',
};

describe('TestPlansPage 执行入口', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.list.mockResolvedValue({ data: [plan], total: 1 });
  });

  it('点击执行后展示结果与筛选/模式摘要', async () => {
    mocks.execute.mockResolvedValue({
      data: {
        run_id: 'r1',
        status: 'failed',
        execution_mode: 'parallel',
        marker_filter: 'smoke',
        total: 2,
        passed: 1,
        failed: 1,
        filtered_out: 3,
        duration: 0.5,
        message: '执行 2 条，失败 1 条',
        results: [
          { test_case_id: 'c1', title: '用例A', order: 1, status: 'passed', duration: 0.2 },
          { test_case_id: 'c2', title: '用例B', order: 2, status: 'failed', duration: 0.3, error: '状态码不符' },
        ],
      },
    });
    render(<TestPlansPage />);
    fireEvent.click(await screen.findByTestId('run-plan-btn'));
    await waitFor(() => expect(mocks.execute).toHaveBeenCalledWith('plan-1'));
    expect(await screen.findByTestId('plan-result-message')).toHaveTextContent('执行 2 条，失败 1 条');
    expect(screen.getByTestId('plan-result-summary')).toHaveTextContent('筛选: smoke');
    expect(screen.getByText('用例B')).toBeInTheDocument();
    expect(screen.getByText('状态码不符')).toBeInTheDocument();
  });

  it('无匹配用例时展示明确提示', async () => {
    mocks.execute.mockResolvedValue({
      data: {
        run_id: 'r2',
        status: 'skipped',
        execution_mode: 'sequential',
        marker_filter: 'smoke',
        total: 0,
        passed: 0,
        failed: 0,
        filtered_out: 2,
        duration: 0,
        message: '没有用例匹配标记筛选 smoke',
        results: [],
      },
    });
    render(<TestPlansPage />);
    fireEvent.click(await screen.findByTestId('run-plan-btn'));
    expect(await screen.findByTestId('plan-result-message')).toHaveTextContent('没有用例匹配标记筛选 smoke');
  });
});
