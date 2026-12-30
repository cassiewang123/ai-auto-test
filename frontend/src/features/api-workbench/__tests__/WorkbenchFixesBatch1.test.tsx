import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ApiMockView from '../components/subviews/ApiMockView';
import ApiLinkedCasesView from '../components/subviews/ApiLinkedCasesView';
import AiAssistPanel from '../components/utility/AiAssistPanel';
import { useExecuteRequest } from '../hooks/useExecuteRequest';
import { useWorkbenchStore } from '../store/useWorkbenchStore';
import { createEmptyDraft } from '../utils/draftMapper';

const { mockApiMocks, aiApiMocks, apiCaseRecordMocks, executionMocks, msgMocks } = vi.hoisted(
  () => ({
    mockApiMocks: {
      list: vi.fn(),
      create: vi.fn(),
      toggle: vi.fn(),
      delete: vi.fn(),
    },
    aiApiMocks: {
      recommendAssertions: vi.fn(),
      analyzeFailure: vi.fn(),
      generateTestCases: vi.fn(),
    },
    apiCaseRecordMocks: {
      list: vi.fn(),
      bulkImport: vi.fn(),
    },
    executionMocks: {
      run: vi.fn(),
      runMultipart: vi.fn(),
    },
    msgMocks: {
      info: vi.fn(),
      error: vi.fn(),
      warning: vi.fn(),
      success: vi.fn(),
    },
  })
);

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
  mockApi: mockApiMocks,
  aiApi: aiApiMocks,
  apiCaseRecordApi: apiCaseRecordMocks,
  executionApi: executionMocks,
}));

function makeWrapper() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  function TestQueryWrapper({ children }: { children: React.ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  }
  return TestQueryWrapper;
}

describe('Batch 1 workbench fixes', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    useWorkbenchStore.getState().resetAll();
    mockApiMocks.list.mockResolvedValue({ data: [], total: 0 });
    apiCaseRecordMocks.list.mockResolvedValue({ data: [], total: 0 });
    apiCaseRecordMocks.bulkImport.mockResolvedValue({ data: { created: 1 } });
    aiApiMocks.recommendAssertions.mockResolvedValue({ data: { assertions: [] } });
    aiApiMocks.analyzeFailure.mockResolvedValue({ data: { summary: 'ok' } });
    aiApiMocks.generateTestCases.mockResolvedValue({ data: { cases: [{ title: '用例1' }] } });
  });

  it('paginates ApiMockView with page_size=100 instead of 200', async () => {
    const Wrapper = makeWrapper();
    render(
      <Wrapper>
        <ApiMockView
          projectId="p1"
          draft={createEmptyDraft({ method: 'GET', url: '/api/v1/orders' })}
          lastResult={null}
        />
      </Wrapper>
    );

    await waitFor(() => {
      expect(mockApiMocks.list).toHaveBeenCalledWith({ page: 1, page_size: 100 });
    });
  });

  it('normalizes AiAssistPanel payloads for analyzeFailure and recommendAssertions', async () => {
    const Wrapper = makeWrapper();
    const baseResult = {
      test_case_id: '',
      status: 'failed',
      duration: 0.25,
      request: { method: 'POST', url: '/api/orders', headers: {}, params: {} },
      response: {
        status_code: 500,
        headers: {},
        body: [1, 2, 3],
        elapsed: 0.25,
        text: '[1,2,3]',
      },
      assertion_results: [],
      extracted_variables: [],
      error_message: 'boom',
      executed_at: '2026-12-29T10:00:00Z',
    };

    const { rerender } = render(
      <Wrapper>
        <AiAssistPanel
          draft={createEmptyDraft({ method: 'POST', url: '/api/orders' })}
          result={baseResult}
          onAppendAssertions={vi.fn()}
        />
      </Wrapper>
    );

    // Array body is wrapped into { items: [...] }
    fireEvent.click(screen.getByRole('button', { name: /基于本次响应生成断言/ }));
    await waitFor(() => {
      expect(aiApiMocks.recommendAssertions).toHaveBeenCalledWith({
        response_sample: { items: [1, 2, 3] },
      });
    });

    // Failure analysis sends valid ExecutionResult containing test_case_id
    fireEvent.click(screen.getByRole('button', { name: /分析本次执行结果/ }));
    await waitFor(() => {
      expect(aiApiMocks.analyzeFailure).toHaveBeenCalledWith(
        expect.objectContaining({
          test_case_id: 'adhoc',
          status: 'failed',
          duration: 0.25,
          assertion_results: [],
          extracted_variables: [],
        })
      );
    });

    // Plain non-JSON response warns instead of firing 422
    aiApiMocks.recommendAssertions.mockClear();
    rerender(
      <Wrapper>
        <AiAssistPanel
          draft={createEmptyDraft({ method: 'GET', url: '/health' })}
          result={{
            ...baseResult,
            response: {
              status_code: 200,
              headers: {},
              body: null,
              elapsed: 0.05,
              text: 'plain text response',
            },
          }}
          onAppendAssertions={vi.fn()}
        />
      </Wrapper>
    );
    fireEvent.click(screen.getByRole('button', { name: /基于本次响应生成断言/ }));
    await waitFor(() => {
      expect(msgMocks.warning).toHaveBeenCalled();
    });
    expect(aiApiMocks.recommendAssertions).not.toHaveBeenCalled();
  });

  it('parses JSON body and includes name in ApiLinkedCasesView AI generate request', async () => {
    const Wrapper = makeWrapper();
    render(
      <Wrapper>
        <ApiLinkedCasesView
          projectId="p1"
          draft={createEmptyDraft({
            title: '创建订单',
            method: 'POST',
            url: '/api/orders',
            bodyMode: 'raw',
            rawLanguage: 'json',
            body: '{"amount": 100, "currency": "CNY"}',
          })}
          onLoadToDebug={vi.fn()}
        />
      </Wrapper>
    );

    fireEvent.click(screen.getByRole('button', { name: /AI 生成并关联用例/ }));
    await waitFor(() => {
      expect(aiApiMocks.generateTestCases).toHaveBeenCalledWith({
        source_type: 'interface',
        source_data: expect.objectContaining({
          name: '创建订单',
          title: '创建订单',
          body: { amount: 100, currency: 'CNY' },
        }),
        options: expect.objectContaining({
          max_cases: expect.any(Number),
        }),
      });
    });
  });

  it('handles canceled request with info toast and ignores stale superseded request errors', async () => {
    const tabId = useWorkbenchStore.getState().openNewDraftTab({
      title: '测试请求',
      method: 'GET',
      url: 'https://api.example.com/ping',
    });

    const Wrapper = makeWrapper();
    const { result } = renderHook(
      () => useExecuteRequest({ projectId: 'p1', environmentId: 'e1' }),
      { wrapper: Wrapper }
    );

    // 1. User cancels active request
    let rejectFirst!: (err: unknown) => void;
    executionMocks.run.mockImplementationOnce(
      () =>
        new Promise((_resolve, reject) => {
          rejectFirst = reject;
        })
    );

    let firstPromise!: Promise<void>;
    act(() => {
      firstPromise = result.current.executeTab(tabId);
    });
    expect(useWorkbenchStore.getState().runtime[tabId]?.loading).toBe(true);

    act(() => {
      result.current.cancelTab(tabId);
      rejectFirst(Object.assign(new Error('canceled'), { code: 'ERR_CANCELED', name: 'CanceledError' }));
    });
    await act(async () => {
      await firstPromise;
    });
    expect(msgMocks.info).toHaveBeenCalledWith('已取消请求');
    expect(msgMocks.error).not.toHaveBeenCalled();
    expect(useWorkbenchStore.getState().runtime[tabId]?.loading).toBe(false);

    // 2. Rapid double-send: stale aborted first request must not clear second request's loading state
    msgMocks.info.mockClear();
    let rejectStale!: (err: unknown) => void;
    let resolveSecond!: (val: unknown) => void;
    executionMocks.run
      .mockImplementationOnce(
        () =>
          new Promise((_resolve, reject) => {
            rejectStale = reject;
          })
      )
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveSecond = resolve;
          })
      );

    let p1!: Promise<void>;
    let p2!: Promise<void>;
    act(() => {
      p1 = result.current.executeTab(tabId);
      p2 = result.current.executeTab(tabId);
    });
    expect(useWorkbenchStore.getState().runtime[tabId]?.loading).toBe(true);

    act(() => {
      rejectStale(Object.assign(new Error('canceled'), { code: 'ERR_CANCELED', name: 'CanceledError' }));
    });
    await act(async () => {
      await p1;
    });
    // Still loading because second request is active!
    expect(useWorkbenchStore.getState().runtime[tabId]?.loading).toBe(true);
    expect(msgMocks.info).not.toHaveBeenCalled();

    act(() => {
      resolveSecond({
        data: {
          test_case_id: 't1',
          status: 'passed',
          duration: 0.1,
          request: { method: 'GET', url: 'https://api.example.com/ping', headers: {}, params: {} },
          response: { status_code: 200, headers: {}, body: { ok: true }, elapsed: 0.1, text: '' },
          assertion_results: [],
          extracted_variables: [],
          error_message: null,
          executed_at: '2026-12-29T10:00:00Z',
        },
      });
    });
    await act(async () => {
      await p2;
    });
    expect(useWorkbenchStore.getState().runtime[tabId]?.loading).toBe(false);
    expect(useWorkbenchStore.getState().runtime[tabId]?.lastResult?.status).toBe('passed');
  });
});
