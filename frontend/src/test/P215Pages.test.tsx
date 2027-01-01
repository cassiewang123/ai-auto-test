import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import MockServicePage from '../pages/MockServicePage';
import ContractsPage from '../pages/ContractsPage';
import WorkflowsPage from '../pages/WorkflowsPage';

const mocks = vi.hoisted(() => ({
  mockList: vi.fn(),
  mockCreate: vi.fn(),
  mockUpdate: vi.fn(),
  mockDelete: vi.fn(),
  mockToggle: vi.fn(),
  contractList: vi.fn(),
  contractCreate: vi.fn(),
  contractVersions: vi.fn(),
  contractAddVersion: vi.fn(),
  contractDiff: vi.fn(),
  contractValidate: vi.fn(),
  workflowList: vi.fn(),
  workflowCreate: vi.fn(),
  workflowUpdate: vi.fn(),
  workflowRemove: vi.fn(),
  workflowPublish: vi.fn(),
  workflowRun: vi.fn(),
  projectListAll: vi.fn(),
}));

vi.mock('../services/api', () => ({
  mockApi: {
    list: (...args: unknown[]) => mocks.mockList(...args),
    create: (...args: unknown[]) => mocks.mockCreate(...args),
    update: (...args: unknown[]) => mocks.mockUpdate(...args),
    delete: (...args: unknown[]) => mocks.mockDelete(...args),
    toggle: (...args: unknown[]) => mocks.mockToggle(...args),
  },
  contractApi: {
    list: (...args: unknown[]) => mocks.contractList(...args),
    create: (...args: unknown[]) => mocks.contractCreate(...args),
    versions: (...args: unknown[]) => mocks.contractVersions(...args),
    addVersion: (...args: unknown[]) => mocks.contractAddVersion(...args),
    diff: (...args: unknown[]) => mocks.contractDiff(...args),
    validate: (...args: unknown[]) => mocks.contractValidate(...args),
  },
  workflowApi: {
    list: (...args: unknown[]) => mocks.workflowList(...args),
    create: (...args: unknown[]) => mocks.workflowCreate(...args),
    update: (...args: unknown[]) => mocks.workflowUpdate(...args),
    remove: (...args: unknown[]) => mocks.workflowRemove(...args),
    publish: (...args: unknown[]) => mocks.workflowPublish(...args),
    run: (...args: unknown[]) => mocks.workflowRun(...args),
  },
  projectApi: {
    listAll: (...args: unknown[]) => mocks.projectListAll(...args),
  },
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

class TestResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}

describe('P2-15 前端页面：Mock 高级表单 / 契约 / 工作流', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockMatchMedia();
    Object.defineProperty(globalThis, 'ResizeObserver', {
      configurable: true,
      value: TestResizeObserver,
    });
    mocks.projectListAll.mockResolvedValue({ data: [] });
    mocks.mockList.mockResolvedValue({ data: [], total: 0 });
    mocks.contractList.mockResolvedValue({ data: [], total: 0 });
    mocks.workflowList.mockResolvedValue({ data: [], total: 0 });
  });

  it('Mock 表单展示已实现高级字段并拒绝展示预留假输入', async () => {
    render(<MockServicePage />);
    fireEvent.click(await screen.findByText('新建 Mock'));
    expect(await screen.findByTestId('mock-match-rules')).toBeInTheDocument();
    expect(screen.getByTestId('mock-response-template-input')).toBeInTheDocument();
    expect(screen.getByTestId('mock-priority-input')).toBeInTheDocument();
    expect(screen.getByTestId('mock-fault-delay-input')).toBeInTheDocument();
    expect(screen.getByTestId('mock-fault-error-rate-input')).toBeInTheDocument();
    expect(screen.getByTestId('mock-fault-error-status-input')).toBeInTheDocument();
    expect(screen.getByTestId('mock-fault-timeout-switch')).toBeInTheDocument();
    expect(screen.getByTestId('mock-fault-disconnect-switch')).toBeInTheDocument();
    expect(screen.getByText(/预留未生效能力/)).toHaveTextContent('stateful_config');
    expect(screen.queryByText('状态化场景配置')).toBeNull();
  });

  it('契约页展示创建/校验结果与破坏性差异分栏', async () => {
    mocks.contractList.mockResolvedValue({
      data: [
        {
          id: 'cv1',
          contract_id: 'c1',
          name: '订单契约',
          version: 1,
          status: 'active',
          openapi_spec: { paths: {} },
          created_at: '2026-01-01T00:00:00Z',
        },
      ],
      total: 1,
    });
    mocks.contractVersions.mockResolvedValue({
      data: [
        { id: 'v1', contract_id: 'c1', name: '订单契约', version: 1, status: 'superseded', openapi_spec: {} },
        { id: 'v2', contract_id: 'c1', name: '订单契约', version: 2, status: 'active', openapi_spec: {} },
      ],
    });
    mocks.contractDiff.mockResolvedValue({
      data: [
        {
          id: 'd1',
          from_version: 1,
          to_version: 2,
          breaking_changes: [{ type: 'response_field_removed', location: '$.note' }],
          non_breaking_changes: [{ type: 'request_field_added', location: '$.extra' }],
        },
      ],
    });
    mocks.contractValidate.mockResolvedValue({
      data: { contract_id: 'c1', version: 2, passed: false, issues: [{ type: 'path_not_found', message: '路径 /x 未在契约中定义' }] },
    });

    render(<ContractsPage />);
    expect(await screen.findByText('订单契约')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('contract-diff-btn'));
    expect(await screen.findByTestId('contract-diff-result')).toHaveTextContent('破坏性变更（1）');
    expect(screen.getByTestId('contract-diff-result')).toHaveTextContent('非破坏性变更（1）');

    fireEvent.click(screen.getByTestId('contract-validate-btn'));
    const result = await screen.findByTestId('contract-validate-result');
    expect(result).toHaveTextContent('校验未通过');
    expect(result).toHaveTextContent('路径 /x 未在契约中定义');
  });

  it('工作流页运行后展示 succeeded 与节点耗时/错误', async () => {
    mocks.workflowList.mockResolvedValue({
      data: [
        {
          id: 'w1',
          name: '冒烟链路',
          status: 'published',
          version: 2,
          nodes: [{ id: 'n1' }],
          edges: [],
        },
      ],
      total: 1,
    });
    mocks.workflowRun.mockResolvedValue({
      data: {
        id: 'r1',
        workflow_id: 'w1',
        workflow_version: 2,
        status: 'succeeded',
        started_at: '2026-01-01T00:00:00.000Z',
        finished_at: '2026-01-01T00:00:00.250Z',
        node_results: [
          { node_id: 'n1', node_type: 'http_request', status: 'succeeded', duration_ms: 12.5, error: null },
          { node_id: 'n2', node_type: 'delay', status: 'succeeded', duration_ms: 200.2, error: null },
        ],
        error_message: null,
      },
    });

    render(<WorkflowsPage />);
    expect(await screen.findByText('冒烟链路')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('workflow-run-btn'));
    const result = await screen.findByTestId('workflow-run-result');
    expect(result).toHaveTextContent('运行成功');
    expect(result).toHaveTextContent('succeeded');
    expect(result).toHaveTextContent('200.2');
    expect(result).toHaveTextContent('delay');
    expect(mocks.workflowRun).toHaveBeenCalledWith('w1', {});
  });
});
