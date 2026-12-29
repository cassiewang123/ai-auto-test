import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import RequestPane from '../components/request/RequestPane';
import { createEmptyDraft } from '../utils/draftMapper';
import type { WorkbenchTab } from '../store/types';

vi.mock('../../../services/api', () => ({
  dbAssertionApi: {
    list: vi.fn().mockResolvedValue({ data: [] }),
  },
}));

function makeTab(overrides: Partial<WorkbenchTab> = {}): WorkbenchTab {
  return {
    id: 'case-1',
    kind: 'case',
    caseId: 'case-1',
    title: '创建订单',
    method: 'POST',
    isPreview: false,
    isDirty: true,
    activeSubView: 'debug',
    activeRequestTab: 'body',
    activeResponseTab: 'body',
    ...overrides,
  };
}

function renderPane(props: Partial<Parameters<typeof RequestPane>[0]> = {}) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const onSend = vi.fn();
  const onCancel = vi.fn();
  const onSave = vi.fn();
  const onDraftChange = vi.fn();

  render(
    <QueryClientProvider client={client}>
      <RequestPane
        tab={makeTab()}
        draft={createEmptyDraft({ method: 'POST', url: '/orders/:id', bodyMode: 'form-data' })}
        loading={false}
        saving={false}
        availableCases={[]}
        allGroupPaths={['订单模块']}
        variableNames={['epToken']}
        variableMap={{}}
        onDraftChange={onDraftChange}
        onActiveSectionChange={vi.fn()}
        onSend={onSend}
        onCancel={onCancel}
        onSave={onSave}
        onOpenCurlImport={vi.fn()}
        {...props}
      />
    </QueryClientProvider>
  );

  return { onSend, onCancel, onSave, onDraftChange };
}

describe('RequestPane', () => {
  it('triggers send, save, and displays unified form-data editor and path tab', () => {
    const { onSend, onSave } = renderPane();
    expect(screen.getByTestId('wb-form-data-editor')).toBeInTheDocument();
    expect(screen.getByText(/Path/)).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('wb-send-btn'));
    expect(onSend).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByTestId('wb-save-btn'));
    expect(onSave).toHaveBeenCalledTimes(1);
  });

  it('switches send button to cancel button while executing', () => {
    const { onCancel } = renderPane({ loading: true });
    expect(screen.queryByTestId('wb-send-btn')).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId('wb-cancel-btn'));
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it('adds text and file rows inside form-data editor', () => {
    const { onDraftChange } = renderPane();
    fireEvent.click(screen.getByText('添加文本字段'));
    expect(onDraftChange).toHaveBeenCalledWith(
      expect.objectContaining({
        formFiles: [expect.objectContaining({ fieldType: 'text' })],
      })
    );

    fireEvent.click(screen.getByText('添加文件字段'));
    expect(onDraftChange).toHaveBeenCalledWith(
      expect.objectContaining({
        formFiles: [expect.objectContaining({ fieldType: 'file' })],
      })
    );
  });

  it('opens secondary tabs menu and renders request context summary', async () => {
    const onActiveSectionChange = vi.fn();
    renderPane({ onActiveSectionChange });

    expect(screen.getByTestId('wb-request-context-summary')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('wb-request-more-tabs'));
    const cookieItem = await screen.findByText('Cookie 会话');
    fireEvent.click(cookieItem);
    expect(onActiveSectionChange).toHaveBeenCalledWith('cookies');
  });
});
