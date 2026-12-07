import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import AutoTestPage from '../pages/AutoTestPage';

vi.mock('../services/api', () => ({
  autoTestApi: {
    listRuns: vi.fn().mockResolvedValue({ data: [], total: 0 }),
    analyze: vi.fn(),
    createRun: vi.fn(),
    getRun: vi.fn(),
    deleteRun: vi.fn(),
    exportReport: vi.fn(),
  },
  apiGroupApi: {
    list: vi.fn().mockResolvedValue({
      groups: [{ id: 'group-1', path: 'demo/orders', name: 'orders', case_count: 2 }],
      total: 1,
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

describe('AutoTestPage', () => {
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
});
