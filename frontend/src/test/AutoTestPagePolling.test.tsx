import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import AutoTestPage from '../pages/AutoTestPage';
import { KeepAliveActiveContext } from '../components/KeepAliveOutlet';

const mocks = vi.hoisted(() => ({
  listRuns: vi.fn(),
  getRun: vi.fn(),
}));

vi.mock('../services/api', () => ({
  autoTestApi: {
    listRuns: mocks.listRuns,
    getRun: mocks.getRun,
    listCodeTables: vi.fn().mockResolvedValue({ data: [] }),
    analyze: vi.fn(),
    applyFixes: vi.fn(),
    createRun: vi.fn(),
    deleteRun: vi.fn(),
    exportReport: vi.fn(),
  },
  apiGroupApi: { list: vi.fn().mockResolvedValue({ groups: [], total: 0 }) },
  environmentApi: { list: vi.fn().mockResolvedValue({ data: [] }) },
  projectApi: { listAll: vi.fn().mockResolvedValue({ data: [] }) },
}));

const RUNNING = {
  id: 'run-1',
  name: '轮询守卫运行',
  group_path: 'demo/orders',
  source_path: '/src',
  status: 'running',
};

function setVisibility(state: 'visible' | 'hidden') {
  Object.defineProperty(document, 'visibilityState', { configurable: true, value: state });
  document.dispatchEvent(new Event('visibilitychange'));
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

describe('AutoTestPage 运行详情轮询守卫 (P2-02)', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.clearAllMocks();
    mocks.listRuns.mockResolvedValue({ data: [RUNNING], total: 1 });
    mocks.getRun.mockResolvedValue({ data: RUNNING });
    setVisibility('visible');
  });

  afterEach(() => {
    setVisibility('visible');
    vi.useRealTimers();
  });

  async function openDrawer() {
    fireEvent.click(await screen.findByRole('button', { name: '轮询守卫运行' }));
    await waitFor(() => expect(mocks.getRun).toHaveBeenCalled());
    await advance(100);
  }

  it('polls while the drawer is open and pauses when it is closed', async () => {
    render(<AutoTestPage />);
    await openDrawer();
    mocks.getRun.mockClear();
    await advance(2100);
    expect(mocks.getRun.mock.calls.length).toBeGreaterThanOrEqual(1);

    fireEvent.click(document.querySelector('.ant-drawer-close') as HTMLElement);
    await advance(300);
    mocks.getRun.mockClear();
    await advance(7000);
    expect(mocks.getRun).not.toHaveBeenCalled();
  });

  it('pauses while the page is hidden and refetches immediately when visible again', async () => {
    render(<AutoTestPage />);
    await openDrawer();

    act(() => setVisibility('hidden'));
    await advance(100);
    mocks.getRun.mockClear();
    await advance(7000);
    expect(mocks.getRun).not.toHaveBeenCalled();

    act(() => setVisibility('visible'));
    await advance(100);
    expect(mocks.getRun).toHaveBeenCalled();
  });

  it('does not poll when the keep-alive tab is inactive', async () => {
    render(
      <KeepAliveActiveContext.Provider value={false}>
        <AutoTestPage />
      </KeepAliveActiveContext.Provider>
    );
    fireEvent.click(await screen.findByRole('button', { name: '轮询守卫运行' }));
    await waitFor(() => expect(mocks.getRun).toHaveBeenCalledTimes(1)); // openRun 自身的一次加载
    mocks.getRun.mockClear();
    await advance(7000);
    expect(mocks.getRun).not.toHaveBeenCalled();
  });
});
