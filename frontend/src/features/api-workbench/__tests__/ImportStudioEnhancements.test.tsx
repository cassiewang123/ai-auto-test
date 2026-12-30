import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Modal } from 'antd';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ImportPage from '../../../pages/ImportPage';

const { mockProjectApi, mockImportApi, mockCaptureApi, mockApiGroupApi, mockTestCaseApi } =
  vi.hoisted(() => ({
    mockProjectApi: {
      listAll: vi.fn(),
      create: vi.fn(),
    },
    mockImportApi: {
      preview: vi.fn(),
      importOpenapi: vi.fn(),
      previewHar: vi.fn(),
      importHar: vi.fn(),
      previewPostman: vi.fn(),
      importPostman: vi.fn(),
      previewDocument: vi.fn(),
      importDocument: vi.fn(),
    },
    mockCaptureApi: {
      scan: vi.fn(),
      import: vi.fn(),
    },
    mockApiGroupApi: {
      list: vi.fn(),
    },
    mockTestCaseApi: {
      list: vi.fn(),
    },
  }));

vi.mock('../../../contexts/WorkspaceContext', () => ({
  useOptionalWorkspace: () => ({
    projects: [{ id: 'p1', name: '电商项目', created_at: '', updated_at: '' }],
    environments: [],
    selectedProjectId: 'p1',
    selectedEnvironmentId: null,
    setSelectedProjectId: vi.fn(),
    setSelectedEnvironmentId: vi.fn(),
    refreshProjects: vi.fn().mockResolvedValue(undefined),
    loading: false,
  }),
}));

vi.mock('../../../services/api', () => ({
  projectApi: mockProjectApi,
  importApi: mockImportApi,
  captureApi: mockCaptureApi,
  apiGroupApi: mockApiGroupApi,
  testCaseApi: mockTestCaseApi,
}));

function renderImport(props?: React.ComponentProps<typeof ImportPage>) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ImportPage {...props} />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe('Import studio Taste Skill redesign & functional upgrades', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockProjectApi.listAll.mockResolvedValue({
      data: [{ id: 'p1', name: '电商项目', created_at: '', updated_at: '' }],
    });
    mockApiGroupApi.list.mockResolvedValue({
      groups: [{ path: '电商/订单', case_count: 5 }],
    });
    mockTestCaseApi.list.mockResolvedValue({
      data: [
        {
          id: 'existing-1',
          method: 'GET',
          url: 'http://localhost:8000/api/v1/orders',
          title: '已有订单列表',
        },
      ],
      total: 1,
    });
    mockImportApi.preview.mockResolvedValue({
      data: {
        total: 2,
        endpoints: [
          {
            title: '获取订单列表',
            description: '',
            group_path: '订单',
            markers: ['api', 'imported'],
            method: 'GET',
            url: 'http://localhost:8000/api/v1/orders',
            headers: {},
            params: {},
            body: null,
            assertions: [],
          },
          {
            title: '创建订单',
            description: '',
            group_path: '订单',
            markers: ['api', 'imported'],
            method: 'POST',
            url: 'http://localhost:8000/api/v1/orders',
            headers: {},
            params: {},
            body: { amount: 1 },
            assertions: [],
          },
        ],
      },
    });
    mockImportApi.importOpenapi.mockResolvedValue({
      data: { total: 1, created: 1, case_ids: ['c-new'], endpoints: [] },
    });
    mockImportApi.previewHar.mockResolvedValue({
      data: {
        total: 1,
        filtered_out_count: 4,
        interfaces: [
          {
            key: 'POST /api/login',
            method: 'POST',
            suggested_name: '登录',
            path: '/api/login',
            full_url: 'https://api.example.com/api/login',
            response_status: 200,
            body: { u: 'a' },
          },
        ],
      },
    });
  });

  afterEach(() => {
    Modal.destroyAll();
  });

  it('detects duplicates, filters by method with zero-result reset, edits inline, and sends only selected_endpoints', async () => {
    renderImport();

    // Readiness panel renders before preview
    expect(await screen.findByTestId('imp-readiness-panel')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /预览解析结果/ }));
    expect(await screen.findByTestId('imp-preview-panel')).toBeInTheDocument();

    // Duplicate badge detects existing GET /api/v1/orders
    expect(await screen.findByTestId('imp-duplicate-badge')).toHaveTextContent('发现 1 个重复');

    // Exclude duplicate -> only POST remains selected
    fireEvent.click(screen.getByTestId('imp-exclude-duplicates-btn'));
    expect(screen.getByRole('button', { name: /导入选中的 1 个接口/ })).toBeInTheDocument();

    // Filter to non-matching keyword -> empty filtered state with reset button
    const searchInput = screen.getByLabelText('筛选预览接口');
    fireEvent.change(searchInput, { target: { value: 'does-not-exist' } });
    expect(screen.getByText('当前筛选条件下没有匹配接口')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重置筛选' }));
    expect(screen.getByText('创建订单')).toBeInTheDocument();

    // Click POST chip to isolate POST row, then expand inline editor and edit title
    fireEvent.click(screen.getByRole('button', { name: /POST\s*1/ }));
    expect(screen.queryByText('获取订单列表')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '编辑 创建订单' }));
    const editor = await screen.findByTestId('imp-inline-editor-1');
    const titleInput = within(editor).getByLabelText('接口标题');
    fireEvent.change(titleInput, { target: { value: '下单接口（已修订）' } });

    fireEvent.click(screen.getByRole('button', { name: /导入选中的 1 个接口/ }));
    await waitFor(() => {
      expect(mockImportApi.importOpenapi).toHaveBeenCalledWith(
        expect.objectContaining({
          project_id: 'p1',
          selected_endpoints: [
            expect.objectContaining({
              method: 'POST',
              title: '下单接口（已修订）',
            }),
          ],
        })
      );
    });
  });

  it('sends exclude_static=true for HAR preview and displays filtered_out_count badge', async () => {
    renderImport();

    fireEvent.click(screen.getByRole('tab', { name: 'HAR 抓包导入' }));
    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const harFile = new File(
      [JSON.stringify({ log: { entries: [] } })],
      'traffic.har',
      { type: 'application/json' }
    );
    fireEvent.change(fileInput, { target: { files: [harFile] } });

    const previewBtn = await screen.findByRole('button', { name: /预览解析结果/ });
    await waitFor(() => expect(previewBtn).not.toBeDisabled());
    fireEvent.click(previewBtn);

    await waitFor(() => {
      expect(mockImportApi.previewHar).toHaveBeenCalledWith(
        expect.objectContaining({
          exclude_static: true,
        })
      );
    });
    expect(await screen.findByTestId('imp-filtered-out-badge')).toHaveTextContent(
      '已过滤 4 条静态资源'
    );
  });
});
