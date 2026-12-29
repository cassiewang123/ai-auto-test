import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import AssertionsPanel from '../components/request/AssertionsPanel';
import PrePostHooksPanel from '../components/request/PrePostHooksPanel';
import RequestPane from '../components/request/RequestPane';
import { createEmptyDraft, draftToExecuteRequest } from '../utils/draftMapper';
import type { WorkbenchTab } from '../store/types';

const { dbCreateMock, dbUpdateMock, dbTestMock } = vi.hoisted(() => ({
  dbCreateMock: vi.fn().mockResolvedValue({ data: { id: 'db-1' } }),
  dbUpdateMock: vi.fn().mockResolvedValue({ data: { id: 'db-1' } }),
  dbTestMock: vi.fn().mockResolvedValue({
    data: { passed: true, sql: 'SELECT COUNT(*) FROM orders', actual: 1 },
  }),
}));

vi.mock('../../../services/api', () => ({
  dbAssertionApi: {
    list: vi.fn().mockResolvedValue({
      data: [
        {
          id: 'db-1',
          test_case_id: 'case-1',
          name: '校验订单数量',
          sql_template: 'SELECT COUNT(*) FROM orders WHERE id = {{orderId}}',
          expected_result: { operator: 'count', field: null, value: 1 },
          is_active: true,
        },
      ],
    }),
    create: (...args: unknown[]) => dbCreateMock(...args),
    update: (...args: unknown[]) => dbUpdateMock(...args),
    delete: vi.fn().mockResolvedValue({ data: {} }),
    test: (...args: unknown[]) => dbTestMock(...args),
  },
}));

function wrap(node: React.ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

describe('M6-B assertions, DB schema alignment, pre-requests, page vars, and cookies', () => {
  it('submits DB assertion with sql_template and expected_result matching backend schema', async () => {
    wrap(
      <AssertionsPanel
        caseId="case-1"
        environmentId="env-1"
        environments={[
          {
            id: 'env-1',
            name: '测试库环境',
            base_url: 'http://api.local',
            variables: {},
            is_active: true,
            created_at: '',
            updated_at: '',
          },
        ]}
        assertions={[]}
        onChange={vi.fn()}
      />
    );

    // 所有 7 个 HTTP 模板均已展示
    expect(screen.getByText('+ 响应包含指定文本')).toBeInTheDocument();
    expect(screen.getByText('+ JSON Schema 校验')).toBeInTheDocument();

    // 列表展示已有 DB 断言并支持编辑与试跑
    expect(await screen.findByText('校验订单数量')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('wb-edit-db-db-1'));
    fireEvent.click(await screen.findByTestId('wb-db-modal-test-btn'));
    await waitFor(() => {
      expect(dbTestMock).toHaveBeenCalledWith('db-1', 'env-1', {});
    });
    expect(await screen.findByText('断言通过')).toBeInTheDocument();

    // 提交编辑验证 payload 字段为 sql_template + expected_result + is_active
    fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }));
    await waitFor(() => {
      expect(dbUpdateMock).toHaveBeenCalledWith(
        'db-1',
        expect.objectContaining({
          test_case_id: 'case-1',
          name: '校验订单数量',
          sql_template: 'SELECT COUNT(*) FROM orders WHERE id = {{orderId}}',
          expected_result: { operator: 'count', field: null, value: 1 },
          is_active: true,
        })
      );
    });
  });

  it('adds editable pre-request cards with body and extract rules', () => {
    const onChange = vi.fn();
    wrap(
      <PrePostHooksPanel
        mode="hooks"
        draft={createEmptyDraft()}
        availableCases={[]}
        variableMap={{}}
        onChange={onChange}
      />
    );

    fireEvent.click(screen.getByTestId('wb-add-pre-request'));
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        preRequests: [
          expect.objectContaining({
            method: 'POST',
            enabled: true,
            extract_rules: [],
          }),
        ],
      })
    );
  });

  it('passes pageVariables and sessionCookies in execute payload and manages Cookie tab', () => {
    const draft = createEmptyDraft({
      url: 'https://api.test/orders',
      pageVariables: [{ id: 'v1', key: 'token', value: 'override-tok', enabled: true }],
    });
    const built = draftToExecuteRequest(
      draft,
      { token: 'env-tok' },
      'env-1',
      'p1',
      [{ name: 'sid', value: 'xyz' }]
    );
    expect(built.request.variables?.token).toBe('override-tok');
    expect(built.request.cookies).toEqual([{ name: 'sid', value: 'xyz' }]);

    const onAddCookie = vi.fn();
    const tab: WorkbenchTab = {
      id: 't1',
      kind: 'draft',
      title: '临时',
      method: 'GET',
      isPreview: false,
      isDirty: false,
      activeSubView: 'debug',
      activeRequestTab: 'cookies',
      activeResponseTab: 'body',
    };
    wrap(
      <RequestPane
        tab={tab}
        draft={draft}
        loading={false}
        saving={false}
        availableCases={[]}
        allGroupPaths={[]}
        variableNames={['token']}
        variableMap={{}}
        sessionCookies={[{ name: 'sid', value: 'xyz' }]}
        onAddCookie={onAddCookie}
        onRemoveCookie={vi.fn()}
        onClearCookies={vi.fn()}
        onDraftChange={vi.fn()}
        onActiveSectionChange={vi.fn()}
        onSend={vi.fn()}
        onCancel={vi.fn()}
        onSave={vi.fn()}
        onOpenCurlImport={vi.fn()}
      />
    );

    fireEvent.change(screen.getByTestId('wb-cookie-name-input'), {
      target: { value: 'theme' },
    });
    fireEvent.change(screen.getByTestId('wb-cookie-value-input'), {
      target: { value: 'dark' },
    });
    fireEvent.click(screen.getByTestId('wb-cookie-add-btn'));
    expect(onAddCookie).toHaveBeenCalledWith({ name: 'theme', value: 'dark' });
  });
});
