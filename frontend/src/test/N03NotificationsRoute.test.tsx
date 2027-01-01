import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { PageTabsProvider } from '../contexts/PageTabsContext';
import PageTabs from '../components/PageTabs';

let currentPath = '';
function LocationProbe() {
  const location = useLocation();
  currentPath = location.pathname;
  return null;
}

function renderAt(path: string) {
  return (
    <MemoryRouter initialEntries={[path]}>
      <PageTabsProvider>
        <LocationProbe />
        <PageTabs />
        <Routes>
          <Route path="/dashboard" element={<div>dashboard-page</div>} />
          <Route path="/notifications" element={<div>notifications-page</div>} />
        </Routes>
      </PageTabsProvider>
    </MemoryRouter>
  );
}

describe('N-03 直达 /notifications 不被带回 /dashboard', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    window.sessionStorage.clear();
    currentPath = '';
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    window.sessionStorage.clear();
  });

  function tabLabels(): string[] {
    return Array.from(container.querySelectorAll<HTMLElement>('.ant-tabs-tab')).map(
      (el) => (el.textContent || '').trim()
    );
  }

  function activeTabLabel(): string | null {
    const active = container.querySelector<HTMLElement>('.ant-tabs-tab-active');
    return active ? (active.textContent || '').trim() : null;
  }

  it('sessionStorage 仅有 /dashboard 标签时直达 /notifications 停留并选中通知管理', () => {
    window.sessionStorage.setItem(
      'airetest.page-tabs',
      JSON.stringify([{ path: '/dashboard', label: '仪表盘' }])
    );
    act(() => {
      root.render(renderAt('/notifications'));
    });
    // 等一轮副作用稳定，确认没有异步弹回 /dashboard
    return new Promise<void>((resolve) => setTimeout(resolve, 80)).then(() => {
      expect(currentPath).toBe('/notifications');
      expect(tabLabels()).toEqual(['仪表盘', '通知管理']);
      expect(activeTabLabel()).toBe('通知管理');
      expect(container.textContent).toContain('notifications-page');
    });
  });

  it('sessionStorage 为空时直达 /notifications 同样停留（首帧空 tabs 不得误跳首页）', () => {
    act(() => {
      root.render(renderAt('/notifications'));
    });
    return new Promise<void>((resolve) => setTimeout(resolve, 80)).then(() => {
      expect(currentPath).toBe('/notifications');
      expect(tabLabels()).toEqual(['通知管理']);
      expect(activeTabLabel()).toBe('通知管理');
    });
  });

  it('隐藏标签页/重复直达保持稳定（模拟多次打开）', () => {
    window.sessionStorage.setItem(
      'airetest.page-tabs',
      JSON.stringify([{ path: '/dashboard', label: '仪表盘' }])
    );
    act(() => {
      root.render(renderAt('/notifications'));
    });
    return new Promise<void>((resolve) => setTimeout(resolve, 50))
      .then(() => {
        act(() => {
          root.render(renderAt('/notifications'));
        });
        return new Promise<void>((r) => setTimeout(r, 50));
      })
      .then(() => {
        expect(currentPath).toBe('/notifications');
        expect(activeTabLabel()).toBe('通知管理');
      });
  });
});
