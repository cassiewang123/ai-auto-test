import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Modal } from 'antd';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ImportPage from '../../../pages/ImportPage';
import WorkbenchTopBar from '../components/WorkbenchTopBar';
import { workbenchQueryKeys } from '../hooks/useApiTreeQuery';

const { mockProjectApi, mockImportApi, mockCaptureApi, mockApiGroupApi, mockWorkspace } =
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
    mockWorkspace: {
      projects: [
        { id: 'proj-1', name: '项目一', created_at: '', updated_at: '' },
        { id: 'proj-2', name: '项目二', created_at: '', updated_at: '' },
      ],
      environments: [],
      selectedProjectId: 'proj-1',
      selectedEnvironmentId: null,
      setSelectedProjectId: vi.fn(),
      setSelectedEnvironmentId: vi.fn(),
      refreshProjects: vi.fn().mockResolvedValue(undefined),
      loading: false,
    },
  }));

vi.mock('../../../contexts/WorkspaceContext', () => ({
  useWorkspace: () => mockWorkspace,
  useOptionalWorkspace: () => mockWorkspace,
}));

vi.mock('../../../services/api', () => ({
  projectApi: mockProjectApi,
  importApi: mockImportApi,
  captureApi: mockCaptureApi,
  apiGroupApi: mockApiGroupApi,
}));

function renderWithQuery(node: React.ReactNode, initialEntries = ['/import']) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');
  const rendered = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={initialEntries}>
        {node}
      </MemoryRouter>
    </QueryClientProvider>
  );
  return { queryClient, invalidateSpy, ...rendered };
}

function renderStandaloneWithRoutes(node: React.ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');
  const rendered = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/import']}>
        <Routes>
          <Route path="/import" element={node} />
          <Route path="/api-workbench" element={<div data-testid="arrived-workbench">workbench</div>} />
          <Route path="/api-list" element={<div data-testid="arrived-api-list">api-list</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
  return { queryClient, invalidateSpy, ...rendered };
}

describe('API workbench import integration', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockWorkspace.selectedProjectId = 'proj-1';
    mockProjectApi.listAll.mockResolvedValue({
      data: [
        { id: 'proj-1', name: '项目一', created_at: '', updated_at: '' },
        { id: 'proj-2', name: '项目二', created_at: '', updated_at: '' },
      ],
    });
    mockApiGroupApi.list.mockResolvedValue({ groups: [] });
    mockImportApi.preview.mockResolvedValue({
      data: {
        total: 1,
        endpoints: [
          {
            title: '查询订单',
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
        ],
      },
    });
    mockImportApi.importOpenapi.mockResolvedValue({
      data: { total: 1, created: 1, case_ids: ['c-1'], endpoints: [] },
    });
    mockImportApi.previewHar.mockResolvedValue({
      data: {
        total: 1,
        interfaces: [
          {
            key: 'GET /api/v1/users',
            method: 'GET',
            suggested_name: '用户列表',
            path: '/api/v1/users',
            full_url: 'https://api.example.com/api/v1/users',
            response_status: 200,
            body: null,
          },
        ],
      },
    });
    mockImportApi.importHar.mockResolvedValue({
      data: { created_count: 1, case_ids: ['c-2'] },
    });
  });

  afterEach(() => {
    Modal.destroyAll();
  });

  it('switches to import view mode and triggers batch import callback from topbar dropdown', async () => {
    const onViewModeChange = vi.fn();
    const onOpenImportCenter = vi.fn();

    renderWithQuery(
      <WorkbenchTopBar
        viewMode="workbench"
        onViewModeChange={onViewModeChange}
        statusCounts={{ all: 0, passed: 0, failed: 0, error: 0, skipped: 0, resolved: 0, none: 0 }}
        statusFilter={null}
        onStatusFilterChange={vi.fn()}
        totalCount={0}
        onNewCase={vi.fn()}
        onOpenBatchExecute={vi.fn()}
        onImportCurl={vi.fn()}
        onOpenImportCenter={onOpenImportCenter}
      />,
      ['/api-workbench']
    );

    const importSegmented = screen.getByRole('radio', { name: /接口导入/ });
    fireEvent.click(importSegmented);
    expect(onViewModeChange).toHaveBeenCalledWith('import');

    fireEvent.click(screen.getByRole('button', { name: /导\s*入/ }));
    const menuItem = await screen.findByText('批量导入（OpenAPI / Postman / HAR / 文档）');
    fireEvent.click(menuItem);
    expect(onOpenImportCenter).toHaveBeenCalledTimes(1);
  });

  it('syncs workspace project_id on standalone OpenAPI and HAR import, invalidates cache, and navigates to /api-workbench', async () => {
    const { invalidateSpy } = renderStandaloneWithRoutes(<ImportPage />);

    // 确认 OpenAPI 项目下拉默认选中 workspace 当前项目「项目一」
    const projectSelect = await screen.findByTestId('import-openapi-project-select');
    await waitFor(() => {
      expect(projectSelect).toHaveTextContent('项目一');
    });

    // 切到粘贴 JSON 并执行预览 + 导入
    fireEvent.click(screen.getByRole('tab', { name: '粘贴 JSON' }));
    const textarea = await screen.findByPlaceholderText(/\{"openapi"/);
    fireEvent.change(textarea, {
      target: { value: '{"openapi":"3.0.0","paths":{"/api/v1/orders":{"get":{}}}}' },
    });
    fireEvent.click(screen.getByRole('button', { name: /预览解析结果/ }));
    const importBtn = await screen.findByRole('button', { name: /导入选中的 1 个接口/ });
    fireEvent.click(importBtn);

    await waitFor(() => {
      expect(mockImportApi.importOpenapi).toHaveBeenCalledWith(
        expect.objectContaining({ project_id: 'proj-1' })
      );
      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: workbenchQueryKeys.all,
      });
    });

    const okBtn = await screen.findByRole('button', { name: /前往 API 工作台/ });
    fireEvent.click(okBtn);
    expect(await screen.findByTestId('arrived-workbench')).toBeInTheDocument();
  });

  it('passes workspace project_id on HAR import', async () => {
    const { invalidateSpy } = renderWithQuery(<ImportPage />);

    fireEvent.click(screen.getByRole('tab', { name: 'HAR 抓包导入' }));
    const harSelect = await screen.findByTestId('import-har-project-select');
    await waitFor(() => {
      expect(harSelect).toHaveTextContent('项目一');
    });

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const harFile = new File(
      [JSON.stringify({ log: { entries: [] } })],
      'sample.har',
      { type: 'application/json' }
    );
    fireEvent.change(fileInput, { target: { files: [harFile] } });

    const previewBtn = await screen.findByRole('button', { name: /预览解析结果/ });
    await waitFor(() => expect(previewBtn).not.toBeDisabled());
    fireEvent.click(previewBtn);

    const importBtn = await screen.findByRole('button', { name: /导入选中的 1 个接口/ });
    fireEvent.click(importBtn);

    await waitFor(() => {
      expect(mockImportApi.importHar).toHaveBeenCalledWith(
        expect.objectContaining({ project_id: 'proj-1' })
      );
      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: workbenchQueryKeys.all,
      });
    });
  });

  it('renders embedded import view with defaultProjectId and returns to workbench on modal OK or back button', async () => {
    const onImportSuccess = vi.fn();
    const onNavigateToWorkbench = vi.fn();

    renderWithQuery(
      <ImportPage
        embedded
        defaultProjectId="proj-2"
        onImportSuccess={onImportSuccess}
        onNavigateToWorkbench={onNavigateToWorkbench}
      />,
      ['/api-workbench']
    );

    expect(await screen.findByTestId('wb-import-view')).toBeInTheDocument();
    const projectSelect = await screen.findByTestId('import-openapi-project-select');
    await waitFor(() => {
      expect(projectSelect).toHaveTextContent('项目二');
    });

    fireEvent.click(screen.getByTestId('wb-import-back-btn'));
    expect(onNavigateToWorkbench).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('tab', { name: '粘贴 JSON' }));
    const textarea = await screen.findByPlaceholderText(/\{"openapi"/);
    fireEvent.change(textarea, {
      target: { value: '{"openapi":"3.0.0","paths":{"/api/v1/orders":{"get":{}}}}' },
    });
    fireEvent.click(screen.getByRole('button', { name: /预览解析结果/ }));
    const importBtn = await screen.findByRole('button', { name: /导入选中的 1 个接口/ });
    fireEvent.click(importBtn);

    await waitFor(() => {
      expect(mockImportApi.importOpenapi).toHaveBeenCalledWith(
        expect.objectContaining({ project_id: 'proj-2' })
      );
      expect(onImportSuccess).toHaveBeenCalledWith({
        source: 'openapi',
        createdCount: 1,
        projectId: 'proj-2',
      });
    });

    const dialog = await screen.findByRole('dialog');
    const okBtn = within(dialog).getByRole('button', { name: /返回调试工作台/ });
    fireEvent.click(okBtn);
    await waitFor(() => {
      expect(mockWorkspace.setSelectedProjectId).toHaveBeenCalledWith('proj-2');
      expect(onNavigateToWorkbench).toHaveBeenCalledTimes(2);
    });
  });
});
