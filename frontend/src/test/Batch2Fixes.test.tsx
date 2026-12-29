import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  listCases: vi.fn(),
  downloadDoc: vi.fn(),
  listProjects: vi.fn(),
  apiGet: vi.fn(),
  apiPut: vi.fn(),
  apiPost: vi.fn(),
  apiDelete: vi.fn(),
  messageSuccess: vi.fn(),
  messageError: vi.fn(),
}));

vi.mock('antd', async () => {
  const actual = await vi.importActual<typeof import('antd')>('antd');
  return {
    ...actual,
    message: {
      ...actual.message,
      success: mocks.messageSuccess,
      error: mocks.messageError,
      warning: vi.fn(),
      info: vi.fn(),
    },
  };
});

vi.mock('../services/api', () => ({
  apiClient: {
    get: (...args: unknown[]) => mocks.apiGet(...args),
    put: (...args: unknown[]) => mocks.apiPut(...args),
    post: (...args: unknown[]) => mocks.apiPost(...args),
    delete: (...args: unknown[]) => mocks.apiDelete(...args),
  },
  testCaseApi: {
    list: (...args: unknown[]) => mocks.listCases(...args),
    batchMove: vi.fn(),
    batchDelete: vi.fn(),
    batchExecute: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    delete: vi.fn(),
    copy: vi.fn(),
    reorder: vi.fn(),
    downloadDoc: (...args: unknown[]) => mocks.downloadDoc(...args),
  },
  executionApi: {
    runSavedCase: vi.fn(),
  },
  projectApi: {
    listAll: (...args: unknown[]) => mocks.listProjects(...args),
  },
  changeLogApi: {
    getByCaseId: vi.fn(),
  },
  dbAssertionApi: {
    list: vi.fn().mockResolvedValue({ data: [] }),
    listByCase: vi.fn().mockResolvedValue({ data: [] }),
  },
  environmentApi: {
    list: vi.fn().mockResolvedValue({ data: [] }),
  },
  apiGroupApi: {
    list: vi.fn().mockResolvedValue({ groups: [], total: 0 }),
  },
}));

vi.mock('../contexts/WorkspaceContext', () => ({
  useWorkspace: () => ({ selectedEnvironmentId: null }),
}));

import NotificationsPage from '../pages/NotificationsPage';
import TestCasesPage from '../pages/TestCasesPage';

const caseFixture = {
  id: 'case-doc-1',
  title: '导出文档测试接口',
  method: 'GET',
  url: '/api/doc-check',
  headers: {},
  params: {},
  body: null,
  markers: [],
  extract_rules: [],
  assertions: [],
  group_path: '默认分组',
  project_id: 'proj-1',
  is_active: true,
  sort_order: 0,
  created_at: '2026-12-01T10:00:00',
  updated_at: '2026-12-01T10:00:00',
};

const channelFixture = {
  id: 'ch-1',
  name: '飞书报警群',
  type: 'feishu',
  webhook_url: '****',
  has_url: true,
  has_secret: true,
  is_active: true,
  created_at: '2026-12-01T10:00:00',
  updated_at: '2026-12-01T10:00:00',
};

describe('Batch 2 regressions', () => {
  const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null);

  beforeEach(() => {
    vi.clearAllMocks();
    mocks.listCases.mockResolvedValue({ data: [caseFixture], total: 1 });
    mocks.downloadDoc.mockResolvedValue(undefined);
    mocks.listProjects.mockResolvedValue({ data: [] });
    mocks.apiGet.mockImplementation((url: string) => {
      if (url === '/notifications/channels') {
        return Promise.resolve({ data: [channelFixture], total: 1 });
      }
      if (url === '/notifications/rules') {
        return Promise.resolve({ data: [], total: 0 });
      }
      if (url === '/notifications/logs') {
        return Promise.resolve({ data: [], total: 0 });
      }
      return Promise.resolve({ data: [], total: 0 });
    });
    mocks.apiPut.mockResolvedValue({ data: channelFixture });
  });

  afterEach(() => {
    openSpy.mockClear();
  });

  it('TestCasesPage calls authenticated downloadDoc instead of window.open', async () => {
    render(
      <MemoryRouter>
        <TestCasesPage />
      </MemoryRouter>
    );

    expect(await screen.findByText('导出文档测试接口')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /下载文档/ }));

    await waitFor(() => {
      expect(mocks.downloadDoc).toHaveBeenCalledWith('case-doc-1');
    });
    expect(openSpy).not.toHaveBeenCalled();
  });

  it('NotificationsPage omits empty secret when editing and includes it when replaced', async () => {
    render(
      <MemoryRouter>
        <NotificationsPage />
      </MemoryRouter>
    );

    expect(await screen.findByText('飞书报警群')).toBeInTheDocument();

    // 1. 留空密钥保存 -> 不应提交 secret 字段
    fireEvent.click(screen.getByRole('button', { name: /编\s*辑|编辑/ }));
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByText('编辑时留空将保留原加签密钥，填写新值将覆盖')
    ).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'OK' }));

    await waitFor(() => {
      expect(mocks.apiPut).toHaveBeenCalledTimes(1);
    });
    const [putUrl1, payload1] = mocks.apiPut.mock.calls[0];
    expect(putUrl1).toBe('/notifications/channels/ch-1');
    expect(payload1).not.toHaveProperty('secret');

    // 2. 填写新密钥保存 -> 应提交新 secret
    fireEvent.click(screen.getByRole('button', { name: /编\s*辑|编辑/ }));
    const dialog2 = await screen.findByRole('dialog');
    const secretInput = within(dialog2).getByPlaceholderText(
      '已配置密钥（留空保持不变）'
    );
    fireEvent.change(secretInput, { target: { value: 'NEW_SEC_123' } });
    fireEvent.click(within(dialog2).getByRole('button', { name: 'OK' }));

    await waitFor(() => {
      expect(mocks.apiPut).toHaveBeenCalledTimes(2);
    });
    const [putUrl2, payload2] = mocks.apiPut.mock.calls[1];
    expect(putUrl2).toBe('/notifications/channels/ch-1');
    expect(payload2.secret).toBe('NEW_SEC_123');
  });
});
