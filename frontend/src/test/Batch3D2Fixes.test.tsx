import { act, useEffect } from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Navigate, Route, Routes, useNavigate } from 'react-router-dom';
import KeepAliveOutlet, {
  type KeepAliveHandle,
  resetKeepAliveRoutes,
  setKeepAliveRoutes,
} from '../components/KeepAliveOutlet';
import RequireAdminRoute from '../components/RequireAdminRoute';
import { useModEnter } from '../hooks/useHotkey';
import { apiClient, authClient } from '../services/http';
import { reportExportApi, performanceTestApi, projectApi, testCaseApi } from '../services/api';
import { authApi } from '../contexts/AuthContext';
import { evaluateRegex, replaceRegex } from '../utils/tools/regexTool';
import { diffTextLines } from '../utils/tools/textDiff';
import PerformanceTestPage from '../pages/PerformanceTestPage';

const mockUseAuth = vi.fn();
vi.mock('../contexts/AuthContext', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../contexts/AuthContext')>();
  return {
    ...actual,
    useAuth: () => mockUseAuth(),
  };
});

function mockMatchMedia() {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
}

describe('Batch 3-D2 fixes ([H-16], [H-18], [H-19])', () => {
  beforeEach(() => {
    mockMatchMedia();
    vi.clearAllMocks();
  });

  afterEach(() => {
    resetKeepAliveRoutes();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('[H-16] KeepAliveOutlet skips caching Navigate routes and unmounts unrefreshed removed tabs', () => {
    const onUnmountA = vi.fn();
    let navTo: ((path: string) => void) | null = null;
    const handleRef: { current: KeepAliveHandle | null } = { current: null };

    function PageA() {
      const navigate = useNavigate();
      useEffect(() => {
        navTo = navigate;
      }, [navigate]);
      useEffect(() => onUnmountA, []);
      return <div data-testid="page-a">Page A</div>;
    }

    function PageB() {
      const navigate = useNavigate();
      useEffect(() => {
        navTo = navigate;
      }, [navigate]);
      return <div data-testid="page-b">Page B</div>;
    }

    setKeepAliveRoutes([
      {
        element: <KeepAliveOutlet handleRef={handleRef} />,
        children: [
          { path: '/a', element: <PageA /> },
          { path: '/b', element: <PageB /> },
          { path: '/old', element: <Navigate to="/b" replace /> },
        ],
      },
    ]);

    const { container } = render(
      <MemoryRouter initialEntries={['/a']}>
        <Routes>
          <Route element={<KeepAliveOutlet handleRef={handleRef} />}>
            <Route path="/a" element={<PageA />} />
            <Route path="/b" element={<PageB />} />
            <Route path="/old" element={<Navigate to="/b" replace />} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    expect(screen.getByTestId('page-a')).toBeInTheDocument();

    act(() => {
      navTo?.('/old');
    });
    expect(container.querySelector('[data-keep-alive-page="/old"]')).toBeNull();
    expect(screen.getByTestId('page-b')).toBeInTheDocument();

    // Closing background tab /a (never refreshed) must immediately unmount it
    expect(container.querySelector('[data-keep-alive-page="/a"]')).not.toBeNull();
    act(() => {
      handleRef.current?.removePage('/a');
    });
    expect(container.querySelector('[data-keep-alive-page="/a"]')).toBeNull();
    expect(onUnmountA).toHaveBeenCalledTimes(1);
  });

  it('[H-16] useModEnter only fires in the active keep-alive tab', () => {
    const firedA = vi.fn();
    const firedB = vi.fn();
    let navTo: ((path: string) => void) | null = null;

    function HotkeyPage({ label, onFire }: { label: string; onFire: () => void }) {
      const navigate = useNavigate();
      useEffect(() => {
        navTo = navigate;
      }, [navigate]);
      useModEnter(onFire, true);
      return <div>{label}</div>;
    }

    setKeepAliveRoutes([
      {
        element: <KeepAliveOutlet />,
        children: [
          { path: '/a', element: <HotkeyPage label="A" onFire={firedA} /> },
          { path: '/b', element: <HotkeyPage label="B" onFire={firedB} /> },
        ],
      },
    ]);

    render(
      <MemoryRouter initialEntries={['/a']}>
        <Routes>
          <Route element={<KeepAliveOutlet />}>
            <Route path="/a" element={<HotkeyPage label="A" onFire={firedA} />} />
            <Route path="/b" element={<HotkeyPage label="B" onFire={firedB} />} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    fireEvent.keyDown(window, { key: 'Enter', ctrlKey: true });
    expect(firedA).toHaveBeenCalledTimes(1);
    expect(firedB).toHaveBeenCalledTimes(0);

    act(() => {
      navTo?.('/b');
    });

    fireEvent.keyDown(window, { key: 'Enter', ctrlKey: true });
    expect(firedA).toHaveBeenCalledTimes(1);
    expect(firedB).toHaveBeenCalledTimes(1);
  });

  it('[H-18] http.ts decodes JSON error message from Blob response', async () => {
    const originalAdapter = apiClient.defaults.adapter;
    apiClient.defaults.adapter = async (config) => {
      const blob = new Blob([JSON.stringify({ message: '无权限导出该报告' })], {
        type: 'application/json',
      });
      throw {
        isAxiosError: true,
        config,
        message: 'Request failed with status code 403',
        response: {
          status: 403,
          statusText: 'Forbidden',
          headers: {},
          config,
          data: blob,
        },
      };
    };

    try {
      await expect(
        apiClient.get('/report-export/r1/pdf', { responseType: 'blob' })
      ).rejects.toThrow('无权限导出该报告');
    } finally {
      apiClient.defaults.adapter = originalAdapter;
    }
  });

  it('[H-18] reportExportApi uses .html extension when PDF falls back to HTML', async () => {
    const downloads: string[] = [];
    const origCreateObjectURL = URL.createObjectURL;
    const origRevokeObjectURL = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:mock-url');
    URL.revokeObjectURL = vi.fn();

    const origCreateElement = document.createElement.bind(document);
    vi.spyOn(document, 'createElement').mockImplementation((tag: string) => {
      const el = origCreateElement(tag);
      if (tag === 'a') {
        vi.spyOn(el, 'click').mockImplementation(() => {
          downloads.push((el as HTMLAnchorElement).download);
        });
      }
      return el;
    });

    const getSpy = vi.spyOn(apiClient, 'get');
    try {
      getSpy.mockResolvedValueOnce(
        new Blob(['<html>fallback</html>'], { type: 'text/html; charset=utf-8' })
      );
      await reportExportApi.exportPdf('run-12345678');

      getSpy.mockResolvedValueOnce(
        new Blob(['%PDF-1.4'], { type: 'application/pdf' })
      );
      await reportExportApi.exportPdf('run-87654321');

      expect(downloads).toEqual([
        '测试报告_run-1234.html',
        '测试报告_run-8765.pdf',
      ]);
    } finally {
      URL.createObjectURL = origCreateObjectURL;
      URL.revokeObjectURL = origRevokeObjectURL;
    }
  });

  it('[H-18] authApi user/role management routes through apiClient rather than authClient', async () => {
    const apiSpy = vi.spyOn(apiClient, 'get').mockResolvedValue({ data: [], total: 0 });
    const authSpy = vi.spyOn(authClient, 'get').mockResolvedValue({ data: [], total: 0 });

    await authApi.listUsers();
    await authApi.listRoles();

    expect(apiSpy).toHaveBeenCalledTimes(2);
    expect(authSpy).not.toHaveBeenCalled();
  });

  it('[H-18] RequireAdminRoute guards admin routes by superuser or explicit permission', () => {
    mockUseAuth.mockReturnValue({
      loading: false,
      user: { id: 'u1', username: 'viewer', is_superuser: false, roles: [] },
    });
    const { rerender } = render(
      <MemoryRouter>
        <RequireAdminRoute permission="user:manage">
          <div data-testid="secret-admin">Admin Only</div>
        </RequireAdminRoute>
      </MemoryRouter>
    );
    expect(screen.queryByTestId('secret-admin')).toBeNull();
    expect(screen.getByText('无权访问')).toBeInTheDocument();

    mockUseAuth.mockReturnValue({
      loading: false,
      user: {
        id: 'u2',
        username: 'mgr',
        is_superuser: false,
        roles: [{ id: 'r1', name: 'mgr', is_active: true, permissions: ['user:manage'] }],
      },
    });
    rerender(
      <MemoryRouter>
        <RequireAdminRoute permission="user:manage">
          <div data-testid="secret-admin">Admin Only</div>
        </RequireAdminRoute>
      </MemoryRouter>
    );
    expect(screen.getByTestId('secret-admin')).toBeInTheDocument();

    mockUseAuth.mockReturnValue({
      loading: false,
      user: { id: 'u3', username: 'root', is_superuser: true, roles: [] },
    });
    rerender(
      <MemoryRouter>
        <RequireAdminRoute>
          <div data-testid="secret-admin">Admin Only</div>
        </RequireAdminRoute>
      </MemoryRouter>
    );
    expect(screen.getByTestId('secret-admin')).toBeInTheDocument();
  });

  it('[H-19] regexTool respects g flag and rejects catastrophic nested quantifiers', () => {
    const single = evaluateRegex('\\d+', '', 'a1 b2 c3');
    expect(single.valid).toBe(true);
    expect(single.matches).toHaveLength(1);
    expect(single.matches[0].value).toBe('1');

    const all = evaluateRegex('\\d+', 'g', 'a1 b2 c3');
    expect(all.valid).toBe(true);
    expect(all.matches).toHaveLength(3);

    expect(replaceRegex('\\d+', '', 'a1 b2', '#')).toBe('a# b2');
    expect(replaceRegex('\\d+', 'g', 'a1 b2', '#')).toBe('a# b#');

    const evil = evaluateRegex('(a+)+$', 'g', `${'a'.repeat(40)}!`);
    expect(evil.valid).toBe(false);
    expect(evil.error).toContain('嵌套量词');
    expect(replaceRegex('(a+)+$', 'g', 'aaaa!', 'x')).toBe('aaaa!');
  });

  it('[H-19] diffTextLines uses LCS on normal inputs and linear fallback on large divergent inputs', () => {
    const normal = diffTextLines('a\nb\nc', 'a\nx\nc');
    expect(normal.algorithm).toBe('lcs');
    expect(normal.added).toBe(1);
    expect(normal.removed).toBe(1);
    expect(normal.unchanged).toBe(2);

    const left = Array.from({ length: 1200 }, (_, i) => `left-${i}`).join('\n');
    const right = Array.from({ length: 1200 }, (_, i) => `right-${i}`).join('\n');
    const large = diffTextLines(left, right);
    expect(large.algorithm).toBe('linear');
    expect(large.added).toBe(1200);
    expect(large.removed).toBe(1200);
  });

  it('[H-19] PerformanceTestPage clears polling and unblocks running state when modal closes', async () => {
    vi.spyOn(performanceTestApi, 'list').mockResolvedValue({
      code: 0,
      message: 'ok',
      data: [{ id: 'perf-1', name: 'Demo Load', case_ids: ['c1'], config: { mode: 'steady', users: 5, spawn_rate: 1, duration: 10 }, status: 'idle', created_at: '2026-12-29T00:00:00Z', updated_at: '2026-12-29T00:00:00Z' }],
      total: 1,
      page: 1,
      page_size: 10,
    });
    vi.spyOn(projectApi, 'listAll').mockResolvedValue({ code: 0, message: 'ok', data: [] });
    vi.spyOn(testCaseApi, 'list').mockResolvedValue({ code: 0, message: 'ok', data: [], total: 0, page: 1, page_size: 100 });
    vi.spyOn(performanceTestApi, 'run').mockResolvedValue({ code: 0, message: 'ok', data: { status: 'running' } });
    vi.spyOn(performanceTestApi, 'getRealtime').mockResolvedValue({
      code: 0,
      message: 'ok',
      data: { status: 'running', latest: { active_users: 5, rps: 12, total_requests: 20, error_rate: 0 } },
    });

    const clearSpy = vi.spyOn(globalThis, 'clearInterval');
    render(<PerformanceTestPage />);

    const runBtn = await screen.findByRole('button', { name: /运\s*行|执\s*行/ });
    fireEvent.click(runBtn);

    await screen.findByText('压测执行中...');
    const closeBtn = screen.getByRole('button', { name: /关\s*闭/ });
    fireEvent.click(closeBtn);

    await waitFor(() => {
      expect(screen.queryByText('压测执行中...')).toBeNull();
    });
    expect(clearSpy).toHaveBeenCalled();
    await waitFor(() => {
      expect(runBtn.closest('button')).not.toHaveClass('ant-btn-loading');
    });
  });
});
