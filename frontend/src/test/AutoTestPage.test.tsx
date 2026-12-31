import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import AutoTestPage from '../pages/AutoTestPage';

const mocks = vi.hoisted(() => ({
  listRuns: vi.fn(),
  analyze: vi.fn(),
  applyFixes: vi.fn(),
  createRun: vi.fn(),
  getRun: vi.fn(),
  deleteRun: vi.fn(),
  exportReport: vi.fn(),
  listCodeTables: vi.fn(),
}));

vi.mock('../services/api', () => ({
  autoTestApi: {
    listRuns: mocks.listRuns,
    analyze: mocks.analyze,
    applyFixes: mocks.applyFixes,
    createRun: mocks.createRun,
    getRun: mocks.getRun,
    deleteRun: mocks.deleteRun,
    exportReport: mocks.exportReport,
    listCodeTables: mocks.listCodeTables,
  },
  apiGroupApi: {
    list: vi.fn().mockResolvedValue({
      groups: [
        { id: 'group-1', path: 'demo/orders', name: 'orders', case_count: 2 },
        { id: 'group-2', path: 'demo/users', name: 'users', case_count: 1 },
      ],
      total: 2,
    }),
  },
  environmentApi: {
    list: vi.fn().mockResolvedValue({
      data: [
        {
          id: 'db-1',
          name: '测试数据库',
          base_url: 'http://db.local',
          db_config: { db_type: 'dm' },
          is_active: true,
        },
        {
          id: 'api-1',
          name: '测试接口',
          base_url: 'http://api.local',
          db_config: null,
          is_active: true,
        },
      ],
    }),
  },
  projectApi: {
    listAll: vi.fn().mockResolvedValue({ data: [] }),
  },
}));

const sampleAnalysis = {
  source: {
    source_path: '/src/orders',
    scanned_files: 12,
    endpoint_count: 4,
    entity_count: 2,
    dto_count: 3,
    warnings: [],
  },
  database: {
    db_type: 'dm',
    table_count: 2,
    tables: [{ name: 'orders', columns: [], primary_key: ['ID'] }],
    warnings: [],
  },
  case_count: 2,
  runnable_count: 2,
  write_like_count: 1,
  param_valid_count: 1,
  param_mismatch_count: 1,
  param_unmatched_count: 0,
  plans: [
    {
      case_id: 'c-bad',
      title: '创建订单',
      group_path: 'demo/orders',
      method: 'GET',
      corrected_method: 'POST',
      url: '/api/orders/save',
      related_table: 'orders',
      generated_variables: {},
      request_data: { params: {}, body: { dclEtpsNo: '3111915005' } },
      path_values: {},
      unresolved_variables: [],
      write_like: true,
      runnable: true,
      param_audit: {
        status: 'mismatch',
        error_count: 2,
        warning_count: 0,
        data_enriched: true,
        matched_source: 'OrderController.save',
        issues: [
          {
            code: 'method_mismatch',
            severity: 'error',
            location: 'method',
            field: 'method',
            message: '请求方法应为 POST，当前用例为 GET',
          },
          {
            code: 'location_mismatch',
            severity: 'error',
            location: 'body',
            field: 'params -> body',
            message: '源码声明使用 @RequestBody，已迁移到 Body',
          },
        ],
        field_diffs: [
          {
            location: 'method',
            field: 'method',
            change: 'replace',
            before: 'GET',
            after: 'POST',
            source: 'source_code',
          },
          {
            location: 'body',
            field: 'dclEtpsNo',
            change: 'replace',
            before: 'BTEST0001',
            after: '3111915005',
            source: 'database_sample',
          },
        ],
        original_request: {
          method: 'GET',
          params: { dclEtpsNo: 'BTEST0001' },
          body: null,
        },
        corrected_request: {
          method: 'POST',
          params: {},
          body: { dclEtpsNo: '3111915005' },
        },
        expected_contract: {
          http_method: 'POST',
          path: '/api/orders/save',
          controller: 'OrderController',
          method_name: 'save',
          file: 'OrderController.java',
          line: 18,
          path_params: [],
          query_params: [],
          header_params: [],
          body_type_name: 'OrderReq',
          body_is_array: false,
          body_is_open: false,
          body_required: true,
          body_fields: [],
          has_multipart_file: false,
        },
      },
    },
    {
      case_id: 'c-ok',
      title: '订单列表',
      group_path: 'demo/orders',
      method: 'GET',
      corrected_method: 'GET',
      url: '/api/orders/list',
      related_table: 'orders',
      generated_variables: {},
      request_data: { params: { page: 1 }, body: null },
      path_values: {},
      unresolved_variables: [],
      write_like: false,
      runnable: true,
      param_audit: {
        status: 'valid',
        error_count: 0,
        warning_count: 0,
        data_enriched: false,
        matched_source: 'OrderController.list',
        issues: [],
        field_diffs: [],
        original_request: { method: 'GET', params: { page: 1 }, body: null },
        corrected_request: { method: 'GET', params: { page: 1 }, body: null },
        expected_contract: null,
      },
    },
  ],
};

async function fillRequiredForm() {
  const groupSelect = await screen.findByLabelText('接口分组');
  fireEvent.mouseDown(groupSelect);
  fireEvent.click(await screen.findByText('demo/orders (2)'));

  fireEvent.change(await screen.findByLabelText('模块源码目录'), {
    target: { value: '/src/orders' },
  });

  const dbSelect = await screen.findByLabelText('数据库环境');
  fireEvent.mouseDown(dbSelect);
  fireEvent.click(await screen.findByText('测试数据库 (dm)'));

  const apiSelect = await screen.findByLabelText('接口环境');
  fireEvent.mouseDown(apiSelect);
  fireEvent.click(await screen.findByText('测试接口'));
}

describe('AutoTestPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.listRuns.mockResolvedValue({ data: [], total: 0 });
    mocks.listCodeTables.mockResolvedValue({ data: [] });
    mocks.analyze.mockResolvedValue({ data: sampleAnalysis });
    mocks.applyFixes.mockResolvedValue({
      data: { updated_count: 1, updated_case_ids: ['c-bad'] },
    });
    mocks.createRun.mockResolvedValue({
      data: { id: 'run-1', name: '测试运行', group_path: 'demo/orders', status: 'queued' },
    });
    mocks.getRun.mockResolvedValue({
      data: { id: 'run-1', name: '测试运行', group_path: 'demo/orders', status: 'succeeded' },
    });
  });

  it('renders the automated data-testing workspace', async () => {
    render(<AutoTestPage />);

    expect(await screen.findByRole('heading', { name: '自动造数测试' })).toBeInTheDocument();
    expect(await screen.findByLabelText('接口分组')).toBeInTheDocument();
    expect(await screen.findByLabelText('模块源码目录')).toBeInTheDocument();
    expect(await screen.findByLabelText('数据库环境')).toBeInTheDocument();
    expect(await screen.findByLabelText('接口环境')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /分析数据/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /开始测试/ })).toBeInTheDocument();
    expect(screen.queryByText('执行写接口')).not.toBeInTheDocument();
  });

  it('analyzes parameter mismatches, filters rows, expands diff, applies fixes, and starts run with corrected params', async () => {
    render(<AutoTestPage />);
    await fillRequiredForm();

    fireEvent.click(screen.getByRole('button', { name: /分析数据/ }));
    expect(await screen.findByText('创建订单')).toBeInTheDocument();
    expect(screen.getByText('订单列表')).toBeInTheDocument();
    expect(screen.getByText('2 处有误')).toBeInTheDocument();
    expect(screen.getByText('传参正确')).toBeInTheDocument();

    // 筛选仅看传参有误
    fireEvent.click(screen.getByRole('button', { name: /传参有误 1/ }));
    expect(screen.getByText('创建订单')).toBeInTheDocument();
    expect(screen.queryByText('订单列表')).not.toBeInTheDocument();

    // 展开行查看 Diff 与源码契约详情
    const expandBtns = document.querySelectorAll('.ant-table-row-expand-icon');
    expect(expandBtns.length).toBeGreaterThan(0);
    fireEvent.click(expandBtns[0]);
    expect(await screen.findByText('传参校验诊断与代码/数据库对照')).toBeInTheDocument();
    expect(screen.getByText(/请求方法应为 POST/)).toBeInTheDocument();
    expect(screen.getByText('3111915005')).toBeInTheDocument();

    // 批量同步修正到用例
    fireEvent.click(screen.getByRole('button', { name: /同步修正到用例 \(1\)/ }));
    const confirmBtn = await screen.findByRole('button', { name: /确\s*定|OK/i });
    fireEvent.click(confirmBtn);
    await waitFor(() => {
      expect(mocks.applyFixes).toHaveBeenCalledWith({
        fixes: [
          expect.objectContaining({
            case_id: 'c-bad',
            method: 'POST',
            update_body: true,
          }),
        ],
      });
    });

    // 启动测试时默认携带 use_corrected_params: true 与已选 case_ids
    fireEvent.click(screen.getByRole('button', { name: /开始测试/ }));
    await waitFor(() => {
      expect(mocks.createRun).toHaveBeenCalledWith(
        expect.objectContaining({
          use_corrected_params: true,
          case_ids: ['c-bad', 'c-ok'],
        })
      );
    });
  });

  it('disables starting a run when all analyzed rows are unchecked (P1-09)', async () => {
    render(<AutoTestPage />);
    await fillRequiredForm();

    fireEvent.click(screen.getByRole('button', { name: /分析数据/ }));
    expect(await screen.findByText('已选 2 / 2 个接口')).toBeInTheDocument();

    const selectAll = document.querySelector(
      '.ant-table-thead .ant-checkbox-input'
    ) as HTMLInputElement;
    expect(selectAll).toBeTruthy();
    fireEvent.click(selectAll);

    expect(await screen.findByText('已选 0 / 2 个接口')).toBeInTheDocument();
    const startBtn = screen.getByRole('button', { name: /开始测试 \(0\)/ });
    expect(startBtn).toBeDisabled();
    fireEvent.click(startBtn);
    expect(mocks.createRun).not.toHaveBeenCalled();
  });

  it('prunes stale selection on re-analysis and clears selection on failed re-analysis (P1-09)', async () => {
    const secondAnalysis = {
      ...sampleAnalysis,
      case_count: 1,
      runnable_count: 1,
      param_mismatch_count: 0,
      param_valid_count: 1,
      plans: [
        {
          ...sampleAnalysis.plans[1],
          case_id: 'c-new',
          title: '新订单查询',
        },
      ],
    };
    mocks.analyze
      .mockResolvedValueOnce({ data: sampleAnalysis })
      .mockResolvedValueOnce({ data: secondAnalysis })
      .mockRejectedValueOnce(new Error('analyze boom'));

    render(<AutoTestPage />);
    await fillRequiredForm();

    fireEvent.click(screen.getByRole('button', { name: /分析数据/ }));
    expect(await screen.findByText('已选 2 / 2 个接口')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /分析数据/ }));
    expect(await screen.findByText('新订单查询')).toBeInTheDocument();
    expect(screen.getByText('已选 1 / 1 个接口')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /开始测试/ }));
    await waitFor(() => {
      expect(mocks.createRun).toHaveBeenCalledWith(
        expect.objectContaining({
          case_ids: ['c-new'],
        })
      );
    });

    mocks.createRun.mockClear();
    fireEvent.click(screen.getByRole('button', { name: /分析数据/ }));
    await waitFor(() => {
      expect(screen.queryByText('新订单查询')).not.toBeInTheDocument();
    });
    expect(screen.getByRole('button', { name: /开始测试/ })).not.toBeDisabled();
  });

  it('clears stale analysis and selection when group_path changes (P1-09)', async () => {
    render(<AutoTestPage />);
    await fillRequiredForm();

    fireEvent.click(screen.getByRole('button', { name: /分析数据/ }));
    expect(await screen.findByText('创建订单')).toBeInTheDocument();

    const groupSelect = screen.getByLabelText('接口分组');
    fireEvent.mouseDown(groupSelect);
    fireEvent.click(await screen.findByText('demo/users (1)'));

    await waitFor(() => {
      expect(screen.queryByText('创建订单')).not.toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole('button', { name: /开始测试/ }));
    await waitFor(() => {
      expect(mocks.createRun).toHaveBeenCalledTimes(1);
    });
    const lastPayload = mocks.createRun.mock.calls[0][0];
    expect(lastPayload.group_path).toBe('demo/users');
    expect(lastPayload.case_ids).toBeUndefined();
  });

  it('preserves hidden selected rows when filtering the analyzed table (P1-09)', async () => {
    render(<AutoTestPage />);
    await fillRequiredForm();

    fireEvent.click(screen.getByRole('button', { name: /分析数据/ }));
    expect(await screen.findByText('已选 2 / 2 个接口')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /传参有误 1/ }));
    expect(screen.getByText('创建订单')).toBeInTheDocument();
    expect(screen.queryByText('订单列表')).not.toBeInTheDocument();
    expect(screen.getByText('已选 2 / 2 个接口')).toBeInTheDocument();

    // Uncheck the single visible row; hidden row c-ok must remain selected.
    const rowCheckbox = document.querySelector(
      '.ant-table-tbody .ant-checkbox-input'
    ) as HTMLInputElement;
    expect(rowCheckbox).toBeTruthy();
    fireEvent.click(rowCheckbox);

    expect(await screen.findByText('已选 1 / 2 个接口')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /开始测试 \(1\)/ }));
    await waitFor(() => {
      expect(mocks.createRun).toHaveBeenCalledWith(
        expect.objectContaining({
          case_ids: ['c-ok'],
        })
      );
    });
  });
});
