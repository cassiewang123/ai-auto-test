import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const apiMocks = vi.hoisted(() => ({
  listCases: vi.fn(),
  batchMove: vi.fn(),
  listProjects: vi.fn(),
  listGroups: vi.fn(),
  messageSuccess: vi.fn(),
}));

vi.mock('antd', async () => {
  const actual = await vi.importActual<typeof import('antd')>('antd');
  return {
    ...actual,
    message: {
      ...actual.message,
      success: apiMocks.messageSuccess,
      error: vi.fn(),
      warning: vi.fn(),
      info: vi.fn(),
    },
  };
});

vi.mock('../services/api', () => ({
  testCaseApi: {
    list: (...args: unknown[]) => apiMocks.listCases(...args),
    batchMove: (...args: unknown[]) => apiMocks.batchMove(...args),
    batchDelete: vi.fn(),
    batchExecute: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    delete: vi.fn(),
    copy: vi.fn(),
    reorder: vi.fn(),
    downloadDoc: vi.fn(),
  },
  executionApi: {
    runSavedCase: vi.fn(),
  },
  projectApi: {
    listAll: (...args: unknown[]) => apiMocks.listProjects(...args),
  },
  changeLogApi: {
    getByCaseId: vi.fn(),
  },
  dbAssertionApi: {
    listByCase: vi.fn().mockResolvedValue({ data: [] }),
  },
  environmentApi: {
    list: vi.fn().mockResolvedValue({ data: [] }),
  },
  apiGroupApi: {
    list: (...args: unknown[]) => apiMocks.listGroups(...args),
  },
}));

vi.mock('../contexts/WorkspaceContext', () => ({
  useWorkspace: () => ({ selectedEnvironmentId: null }),
}));

import TestCasesPage from '../pages/TestCasesPage';

const caseFixture = {
  id: 'case-1',
  title: '待移动接口',
  method: 'POST',
  url: '/api/move',
  headers: {},
  params: {},
  body: null,
  markers: [],
  extract_rules: [],
  assertions: [],
  group_path: '原项目/原分组',
  project_id: 'project-old',
  is_active: true,
  sort_order: 0,
  created_at: '2026-12-01T10:00:00',
  updated_at: '2026-12-01T10:00:00',
};

describe('接口管理 - 批量移动到项目分组', () => {
  beforeEach(() => {
    apiMocks.listCases.mockReset();
    apiMocks.batchMove.mockReset();
    apiMocks.listProjects.mockReset();
    apiMocks.listGroups.mockReset();
    apiMocks.messageSuccess.mockReset();

    apiMocks.listCases.mockResolvedValue({ data: [caseFixture], total: 1 });
    apiMocks.listProjects.mockResolvedValue({
      data: [
        {
          id: 'project-target',
          name: '目标项目',
          created_at: '2026-12-01T10:00:00',
          updated_at: '2026-12-01T10:00:00',
        },
      ],
    });
    apiMocks.listGroups.mockResolvedValue({
      groups: [
        { id: 'group-1', path: '目标项目/回执', name: '回执' },
        { id: 'group-2', path: '目标项目/报文', name: '报文' },
      ],
      total: 2,
    });
    apiMocks.batchMove.mockResolvedValue({ data: { moved: 1 } });
  });

  it('加载目标项目分组并随项目一起提交', async () => {
    render(
      <MemoryRouter>
        <TestCasesPage />
      </MemoryRouter>
    );

    expect(await screen.findByText('待移动接口')).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole('checkbox')[1]);
    fireEvent.click(await screen.findByRole('button', { name: /移动到项目/ }));

    const dialog = await screen.findByRole('dialog');
    const projectSelect = within(dialog).getAllByRole('combobox')[0];
    fireEvent.mouseDown(projectSelect.closest('.ant-select')!);
    await screen.findByRole('option', { name: '目标项目' });
    fireEvent.click(
      Array.from(document.querySelectorAll('.ant-select-item-option')).find(
        (item) => item.textContent === '目标项目'
      )!
    );

    await waitFor(() =>
      expect(apiMocks.listGroups).toHaveBeenCalledWith({
        project_id: 'project-target',
      })
    );

    const groupSelect = within(dialog).getAllByRole('combobox')[1];
    await waitFor(() => {
      expect(groupSelect).not.toBeDisabled();
      expect(groupSelect.closest('.ant-select')).not.toHaveClass('ant-select-loading');
    });
    fireEvent.mouseDown(groupSelect.closest('.ant-select')!);
    await waitFor(() => {
      const target = Array.from(
        document.querySelectorAll('.ant-select-item-option')
      ).find((item) => item.textContent?.includes('回执'));
      expect(target).toBeTruthy();
    });
    fireEvent.click(
      Array.from(document.querySelectorAll('.ant-select-item-option')).find(
        (item) => item.textContent?.includes('回执')
      )!
    );
    fireEvent.click(within(dialog).getByRole('button', { name: 'OK' }));

    await waitFor(() => expect(apiMocks.batchMove).toHaveBeenCalled());
    expect(apiMocks.batchMove).toHaveBeenCalledWith(
      ['case-1'],
      'project-target',
      '目标项目/回执'
    );
  });
});
