import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import ResponsePane from '../components/response/ResponsePane';
import { createEmptyDraft } from '../utils/draftMapper';
import type { TabRuntimeState, WorkbenchTab } from '../store/types';

vi.mock('../../../services/api', () => ({
  mockApi: {
    create: vi.fn().mockResolvedValue({ data: { id: 'm1' } }),
  },
}));

function makeTab(activeResponseTab: WorkbenchTab['activeResponseTab'] = 'body'): WorkbenchTab {
  return {
    id: 'c1',
    kind: 'case',
    caseId: 'c1',
    title: '查询订单',
    method: 'GET',
    isPreview: false,
    isDirty: false,
    activeSubView: 'debug',
    activeRequestTab: 'params',
    activeResponseTab,
  };
}

function makeRuntime(): TabRuntimeState {
  return {
    loading: false,
    diffOpen: false,
    previousResult: {
      test_case_id: 'c1',
      status: 'passed',
      duration: 0.1,
      request: { method: 'GET', url: 'http://api.local/orders' },
      response: {
        status_code: 200,
        headers: { 'Content-Type': 'application/json' },
        body: { code: 0, data: { status: 'PENDING' } },
        elapsed: 0.1,
        text: '',
      },
      assertion_results: [],
      extracted_variables: [],
      error_message: null,
      executed_at: '2026-12-01T00:00:00Z',
    },
    lastResult: {
      test_case_id: 'c1',
      status: 'passed',
      duration: 0.12,
      request: {
        method: 'GET',
        url: 'http://api.local/orders',
        headers: { 'X-Env': 'test' },
        params: { page: 1 },
      },
      response: {
        status_code: 200,
        headers: { 'Content-Type': 'application/json' },
        body: { code: 0, data: { status: 'PAID' } },
        elapsed: 0.12,
        text: '',
      },
      assertion_results: [
        { assertion_type: 'status_code', passed: true, expected: 200, actual: 200 },
      ],
      extracted_variables: [{ name: 'order_status', value: 'PAID', source: 'json_path' }],
      error_message: null,
      executed_at: '2026-12-01T00:01:00Z',
    },
  };
}

describe('ResponsePane', () => {
  it('renders JSON tree picker and allows one-click assertion and extract callbacks', () => {
    const onAddAssertion = vi.fn();
    const onAddExtract = vi.fn();

    render(
      <ResponsePane
        tab={makeTab('body')}
        draft={createEmptyDraft({ method: 'GET', url: '/orders' })}
        runtime={makeRuntime()}
        onActiveSectionChange={vi.fn()}
        onToggleDiff={vi.fn()}
        onAddAssertion={onAddAssertion}
        onAddExtract={onAddExtract}
      />
    );

    expect(screen.getByTestId('wb-response-status')).toHaveTextContent('200 OK');
    expect(screen.getByTestId('wb-response-assertion-summary')).toBeInTheDocument();
    expect(screen.getByTestId('wb-json-tree')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('wb-pick-assert-$.data.status'));
    expect(onAddAssertion).toHaveBeenCalledWith('$.data.status', 'PAID');

    fireEvent.click(screen.getByTestId('wb-pick-extract-$.data.status'));
    expect(onAddExtract).toHaveBeenCalledWith('$.data.status', 'PAID');
  });

  it('renders response diff view when diffOpen is true', () => {
    render(
      <ResponsePane
        tab={makeTab('body')}
        draft={createEmptyDraft()}
        runtime={{ ...makeRuntime(), diffOpen: true }}
        onActiveSectionChange={vi.fn()}
        onToggleDiff={vi.fn()}
        onAddAssertion={vi.fn()}
        onAddExtract={vi.fn()}
      />
    );

    expect(screen.getByTestId('wb-response-diff')).toBeInTheDocument();
    expect(screen.getByText(/新增/)).toBeInTheDocument();
    expect(screen.getByText(/删除/)).toBeInTheDocument();
  });

  it('renders actual request tab with resolved URL and headers', () => {
    render(
      <ResponsePane
        tab={makeTab('actual')}
        draft={createEmptyDraft()}
        runtime={makeRuntime()}
        onActiveSectionChange={vi.fn()}
        onToggleDiff={vi.fn()}
        onAddAssertion={vi.fn()}
        onAddExtract={vi.fn()}
      />
    );

    expect(screen.getByTestId('wb-actual-request')).toBeInTheDocument();
    expect(screen.getByText('http://api.local/orders')).toBeInTheDocument();
  });
});
