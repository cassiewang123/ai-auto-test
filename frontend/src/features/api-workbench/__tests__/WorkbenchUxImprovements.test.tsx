import { useState } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { TestCase } from '../../../types';
import ApiDirectoryTree from '../components/sidebar/ApiDirectoryTree';
import ApiLinkedCasesView from '../components/subviews/ApiLinkedCasesView';
import BatchGenerateCasesModal from '../components/sidebar/BatchGenerateCasesModal';
import WorkbenchTopBar from '../components/WorkbenchTopBar';
import SubViewBar from '../components/tabs/SubViewBar';
import ApiWorkbenchLayout from '../ApiWorkbenchLayout';
import { useWorkbenchStore } from '../store/useWorkbenchStore';
import { createEmptyDraft } from '../utils/draftMapper';

const { aiApiMocks, apiCaseRecordMocks, msgMocks } = vi.hoisted(() => ({
  aiApiMocks: {
    generateTestCases: vi.fn(),
  },
  apiCaseRecordMocks: {
    list: vi.fn(),
    bulkImport: vi.fn(),
    remove: vi.fn(),
  },
  msgMocks: {
    info: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
    success: vi.fn(),
  },
}));

vi.mock('antd', async () => {
  const actual = await vi.importActual<typeof import('antd')>('antd');
  return {
    ...actual,
    message: {
      ...actual.message,
      info: (...args: unknown[]) => msgMocks.info(...args),
      error: (...args: unknown[]) => msgMocks.error(...args),
      warning: (...args: unknown[]) => msgMocks.warning(...args),
      success: (...args: unknown[]) => msgMocks.success(...args),
    },
  };
});

vi.mock('../../../services/api', () => ({
  aiApi: aiApiMocks,
  apiCaseRecordApi: apiCaseRecordMocks,
  apiGroupApi: {
    create: vi.fn(),
    update: vi.fn(),
    remove: vi.fn(),
  },
  testCaseApi: {
    batchMove: vi.fn(),
    reorder: vi.fn(),
    update: vi.fn(),
    copy: vi.fn(),
    delete: vi.fn(),
  },
  projectApi: {
    create: vi.fn(),
  },
}));

function makeCase(overrides: Partial<TestCase> & Pick<TestCase, 'id' | 'title'>): TestCase {
  return {
    method: 'GET',
    url: '/api/v1/demo',
    group_path: '',
    color_tag: null,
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
    ...overrides,
  };
}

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

describe('Workbench UX improvements (font/filter/cases/batch-gen)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    apiCaseRecordMocks.list.mockResolvedValue({ data: [], total: 0 });
    apiCaseRecordMocks.bulkImport.mockResolvedValue({
      data: { created_count: 2, case_ids: ['r1', 'r2'] },
    });
    apiCaseRecordMocks.remove.mockResolvedValue({ data: {} });
    aiApiMocks.generateTestCases.mockResolvedValue({
      data: {
        cases: [
          {
            title: '正常请求',
            method: 'POST',
            url: '/api/orders',
            case_type: 'normal',
            priority: 'P0',
            assertions: [],
          },
        ],
      },
    });
  });

  it('prunes empty folders and auto-expands matching folders when globalStatusFilter is set', async () => {
    const sampleCases: TestCase[] = [
      makeCase({ id: 'c-ok', title: '成功接口', group_path: 'swgd-check/校验' }),
      makeCase({ id: 'c-fail', title: '失败接口', group_path: 'swgd-custom/子模块' }),
    ];
    const groups = [
      { id: 'g1', name: 'swgd-check', parent_path: null, path: 'swgd-check' },
      { id: 'g2', name: 'swgd-custom', parent_path: null, path: 'swgd-custom' },
      { id: 'g3', name: '空模块', parent_path: null, path: '空模块' },
    ];
    const statuses = {
      'c-ok': { status: 'passed', statusCode: 200, duration: 10, executedAt: '' },
      'c-fail': { status: 'failed', statusCode: 500, duration: 20, executedAt: '' },
    };

    wrap(
      <ApiDirectoryTree
        projectId="p1"
        cases={sampleCases}
        groups={groups}
        statuses={statuses}
        loading={false}
        searchText=""
        filter={{ methods: [], statuses: [], ungroupedOnly: false }}
        activeCaseId={null}
        checkable={false}
        checkedCaseIds={[]}
        onCheckedChange={vi.fn()}
        onSelectCase={vi.fn()}
        onNewCaseInGroup={vi.fn()}
        onBatchRunGroup={vi.fn()}
        globalStatusFilter="failed"
      />
    );

    await waitFor(() => {
      expect(screen.getByText('失败接口')).toBeInTheDocument();
    });
    expect(screen.getByText('swgd-custom')).toBeInTheDocument();
    expect(screen.queryByText('swgd-check')).not.toBeInTheDocument();
    expect(screen.queryByText('空模块')).not.toBeInTheDocument();
    expect(screen.queryByText('成功接口')).not.toBeInTheDocument();
  });

  it('queries linked cases by interface_name/interface_url and sends custom max_cases', async () => {
    localStorage.setItem('wb-ai-max-cases', '8');
    wrap(
      <ApiLinkedCasesView
        projectId="p1"
        draft={createEmptyDraft({
          title: '04 添加员工',
          method: 'POST',
          url: '{{baseUrl}}/swgd-imap-enterprise/emp/add?v=1',
        })}
        onLoadToDebug={vi.fn()}
        onOpenCaseLibrary={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(apiCaseRecordMocks.list).toHaveBeenCalledWith({
        page: 1,
        page_size: 100,
        project_id: 'p1',
        interface_name: '04 添加员工',
        interface_url: '/swgd-imap-enterprise/emp/add',
      });
    });

    const countInput = screen.getByLabelText('生成用例条数');
    expect(countInput).toHaveValue('8');
    fireEvent.change(countInput, { target: { value: '6' } });

    fireEvent.click(screen.getByRole('button', { name: /AI 生成并关联用例/ }));
    await waitFor(() => {
      expect(aiApiMocks.generateTestCases).toHaveBeenCalledWith(
        expect.objectContaining({
          source_type: 'interface',
          options: expect.objectContaining({
            max_cases: 6,
            case_types: ['normal', 'exception', 'boundary'],
          }),
        })
      );
    });
    expect(localStorage.getItem('wb-ai-max-cases')).toBe('6');
  });

  it('batch generates cases for multiple selected endpoints and auto-imports them', async () => {
    const sampleCases: TestCase[] = [
      makeCase({ id: 'c1', title: '接口一', method: 'GET', url: '/api/one', group_path: '模块A' }),
      makeCase({ id: 'c2', title: '接口二', method: 'POST', url: '/api/two', group_path: '模块B' }),
    ];
    const onImported = vi.fn();

    wrap(
      <BatchGenerateCasesModal
        open
        onClose={vi.fn()}
        projectId="p1"
        cases={sampleCases}
        allGroupPaths={['模块A', '模块B']}
        initialSelectedIds={['c1', 'c2']}
        onImported={onImported}
        onOpenCaseLibrary={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: '3' }));
    fireEvent.click(screen.getByRole('button', { name: /开始生成 \(2 个接口\)/ }));

    await waitFor(() => {
      expect(aiApiMocks.generateTestCases).toHaveBeenCalledTimes(2);
    });
    expect(aiApiMocks.generateTestCases).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({
        source_data: expect.objectContaining({ name: '接口一' }),
        options: expect.objectContaining({ max_cases: 3 }),
      })
    );
    expect(apiCaseRecordMocks.bulkImport).toHaveBeenCalledWith({
      project_id: 'p1',
      cases: [
        expect.objectContaining({ interface_name: '接口一', group_path: '模块A' }),
        expect.objectContaining({ interface_name: '接口二', group_path: '模块B' }),
      ],
    });
    expect(onImported).toHaveBeenCalledTimes(1);
  });

  it('renders 用例库 segmented tab and 批量生成用例 button in WorkbenchTopBar', () => {
    const onViewModeChange = vi.fn();
    const onOpenBatchGenerate = vi.fn();
    wrap(
      <WorkbenchTopBar
        viewMode="workbench"
        onViewModeChange={onViewModeChange}
        statusCounts={{ all: 2, passed: 1, failed: 1, error: 0, skipped: 0, resolved: 0, none: 0 }}
        statusFilter={null}
        onStatusFilterChange={vi.fn()}
        totalCount={2}
        onNewCase={vi.fn()}
        onOpenBatchExecute={vi.fn()}
        onOpenBatchGenerate={onOpenBatchGenerate}
        onImportCurl={vi.fn()}
      />
    );

    fireEvent.click(screen.getByText('用例库'));
    expect(onViewModeChange).toHaveBeenCalledWith('cases');

    fireEvent.click(screen.getByTestId('wb-topbar-batch-generate'));
    expect(onOpenBatchGenerate).toHaveBeenCalledTimes(1);
  });

  it('supports inline title edit, Enter commit, Escape revert, and empty-blur revert in SubViewBar', () => {
    const baseTab = {
      id: 'case-1',
      kind: 'case' as const,
      caseId: 'case-1',
      title: '保存自定义报表',
      method: 'POST',
      isPreview: false,
      isDirty: false,
      activeSubView: 'debug' as const,
      activeRequestTab: 'body' as const,
      activeResponseTab: 'body' as const,
    };

    function Harness() {
      const [val, setVal] = useState('保存自定义报表');
      return (
        <SubViewBar
          tab={{ ...baseTab, title: val || baseTab.title }}
          groupPath="敏感数据加密"
          titleValue={val}
          onTitleChange={setVal}
          onSubViewChange={vi.fn()}
        />
      );
    }

    wrap(<Harness />);

    // Enter edit mode, type new title, commit with Enter
    fireEvent.click(screen.getByTestId('wb-endpoint-title-btn'));
    const input = screen.getByTestId('wb-endpoint-title-input');
    fireEvent.change(input, { target: { value: '  新报表名称  ' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(screen.getByTestId('wb-endpoint-title-btn')).toHaveTextContent('新报表名称');

    // Edit again, type temporary value, Escape reverts
    fireEvent.click(screen.getByTestId('wb-endpoint-title-btn'));
    const escInput = screen.getByTestId('wb-endpoint-title-input');
    fireEvent.change(escInput, { target: { value: '临时改动' } });
    fireEvent.keyDown(escInput, { key: 'Escape' });
    expect(screen.getByTestId('wb-endpoint-title-btn')).toHaveTextContent('新报表名称');

    // Edit again, clear to empty/spaces, blur reverts to last non-empty title
    fireEvent.click(screen.getByTestId('wb-endpoint-title-btn'));
    const blurInput = screen.getByTestId('wb-endpoint-title-input');
    fireEvent.change(blurInput, { target: { value: '   ' } });
    fireEvent.blur(blurInput);
    expect(screen.getByTestId('wb-endpoint-title-btn')).toHaveTextContent('新报表名称');
  });

  it('wires ApiWorkbenchLayout header title edit into useWorkbenchStore draft and tab state', () => {
    useWorkbenchStore.getState().resetAll();
    const tc = makeCase({ id: 'c-rename', title: '原始接口名', method: 'POST', url: '/api/save' });
    useWorkbenchStore.getState().openCaseTab(tc, { preview: false });

    wrap(<ApiWorkbenchLayout />);

    fireEvent.click(screen.getByTestId('wb-endpoint-title-btn'));
    const input = screen.getByTestId('wb-endpoint-title-input');
    fireEvent.change(input, { target: { value: '' } });
    expect(input).toHaveValue('');
    fireEvent.change(input, { target: { value: '修改后接口名' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    const state = useWorkbenchStore.getState();
    expect(state.drafts['c-rename']?.title).toBe('修改后接口名');
    expect(state.tabs.find((t) => t.id === 'c-rename')?.title).toBe('修改后接口名');
    expect(state.tabs.find((t) => t.id === 'c-rename')?.isDirty).toBe(true);
  });

  it('applies directory-tree rename to a dirty tab, recomputes isDirty from real diff, and warns when an unsaved inline title is overwritten', async () => {
    const services = await import('../../../services/api');
    (services.testCaseApi.update as any).mockResolvedValue({
      data: makeCase({ id: 'c-tree-rename', title: '树重命名标题' }),
    });
    useWorkbenchStore.getState().resetAll();
    const tc = makeCase({ id: 'c-tree-rename', title: '原始标题', method: 'POST', url: '/api/save' });
    useWorkbenchStore.getState().openCaseTab(tc, { preview: false });
    useWorkbenchStore.getState().updateDraft('c-tree-rename', { title: '内联未保存标题' });

    wrap(
      <ApiDirectoryTree
        projectId="p1"
        cases={[tc]}
        groups={[]}
        statuses={{}}
        loading={false}
        searchText=""
        filter={{ methods: [], statuses: [], ungroupedOnly: false }}
        activeCaseId="c-tree-rename"
        checkable={false}
        checkedCaseIds={[]}
        onCheckedChange={vi.fn()}
        onSelectCase={vi.fn()}
        onNewCaseInGroup={vi.fn()}
        onBatchRunGroup={vi.fn()}
      />
    );

    // 打开右键重命名弹窗：应预填当前未保存的内联标题（不静默丢弃）
    fireEvent.contextMenu(await screen.findByTestId('wb-tree-case-c-tree-rename'));
    fireEvent.click(await screen.findByText('重命名接口'));
    const titleInput = await screen.findByPlaceholderText('输入接口名称');
    expect(titleInput).toHaveValue('内联未保存标题');

    fireEvent.change(titleInput, { target: { value: '树重命名标题' } });
    fireEvent.click(screen.getByRole('button', { name: '确 定' }));

    await waitFor(() => {
      expect((services.testCaseApi.update as any)).toHaveBeenCalledWith('c-tree-rename', { title: '树重命名标题' });
    });
    const state = useWorkbenchStore.getState();
    expect(state.tabs.find((t) => t.id === 'c-tree-rename')?.title).toBe('树重命名标题');
    expect(state.drafts['c-tree-rename']?.title).toBe('树重命名标题');
    // 仅标题有差异，重命名落库后不再残留「未保存修改」假脏标记
    expect(state.tabs.find((t) => t.id === 'c-tree-rename')?.isDirty).toBe(false);
    expect(msgMocks.warning).toHaveBeenCalledWith(
      expect.stringContaining('尚未保存的标题修改已被本次重命名覆盖')
    );
  });

  it('keeps isDirty when another field is still modified after a directory-tree rename', async () => {
    const services = await import('../../../services/api');
    (services.testCaseApi.update as any).mockResolvedValue({
      data: makeCase({ id: 'c-tree-rename-2', title: '树重命名标题2' }),
    });
    useWorkbenchStore.getState().resetAll();
    const tc = makeCase({ id: 'c-tree-rename-2', title: '原始标题2', method: 'POST', url: '/api/save' });
    useWorkbenchStore.getState().openCaseTab(tc, { preview: false });
    useWorkbenchStore.getState().updateDraft('c-tree-rename-2', { title: '内联2', url: '/api/changed' });
    const ok = useWorkbenchStore.getState().applySavedCaseTitle('c-tree-rename-2', '树重命名标题2');
    expect(ok).toBe(true);
    const state = useWorkbenchStore.getState();
    expect(state.tabs.find((t) => t.id === 'c-tree-rename-2')?.isDirty).toBe(true);
    expect(state.tabs.find((t) => t.id === 'c-tree-rename-2')?.title).toBe('树重命名标题2');
    expect(state.drafts['c-tree-rename-2']?.url).toBe('/api/changed');
  });

  it('isolates inline title input events and enforces a single active rename entry point', async () => {
    useWorkbenchStore.getState().resetAll();
    const tc = makeCase({ id: 'c-inline-3', title: '原标题3', method: 'POST', url: '/api/save' });
    useWorkbenchStore.getState().openCaseTab(tc, { preview: false });
    const parentClick = vi.fn();
    const parentDoubleClick = vi.fn();
    const parentKey = vi.fn();
    const parentContext = vi.fn();
    const state = useWorkbenchStore.getState();
    const tab = state.tabs.find((t) => t.id === 'c-inline-3')!;
    wrap(
      <div
        data-testid="event-parent"
        onClick={parentClick}
        onDoubleClick={parentDoubleClick}
        onKeyDown={parentKey}
        onContextMenu={parentContext}
      >
        <SubViewBar
          tab={tab}
          titleValue={state.drafts['c-inline-3']?.title ?? tab.title}
          onTitleChange={(next) => useWorkbenchStore.getState().updateDraft('c-inline-3', { title: next })}
          onSubViewChange={vi.fn()}
        />
      </div>
    );

    fireEvent.click(screen.getByTestId('wb-endpoint-title-btn'));
    parentClick.mockClear();
    const input = screen.getByTestId('wb-endpoint-title-input');
    fireEvent.click(input);
    fireEvent.doubleClick(input);
    fireEvent.contextMenu(input);
    fireEvent.keyDown(input, { key: 'a' });
    expect(parentClick).not.toHaveBeenCalled();
    expect(parentDoubleClick).not.toHaveBeenCalled();
    expect(parentContext).not.toHaveBeenCalled();
    expect(parentKey).not.toHaveBeenCalled();

    // 内联编辑进行中时，目录树右键重命名接管重命名态，内联编辑退出
    expect(useWorkbenchStore.getState().titleEditOwner).toEqual({ caseId: 'c-inline-3', source: 'inline' });
    useWorkbenchStore.getState().setTitleEditOwner({ caseId: 'c-inline-3', source: 'tree' });
    await waitFor(() => {
      expect(screen.queryByTestId('wb-endpoint-title-input')).not.toBeInTheDocument();
    });
    // 树重命名进行中时，内联编辑不能抢占
    fireEvent.click(screen.getByTestId('wb-endpoint-title-btn'));
    expect(screen.queryByTestId('wb-endpoint-title-input')).not.toBeInTheDocument();
    // 树重命名完成后释放 owner，可以重新进入内联编辑
    useWorkbenchStore.getState().setTitleEditOwner(null);
    fireEvent.click(screen.getByTestId('wb-endpoint-title-btn'));
    expect(screen.getByTestId('wb-endpoint-title-input')).toBeInTheDocument();
  });
});
