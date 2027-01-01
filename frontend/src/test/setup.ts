import '@testing-library/jest-dom'
import { act, cleanup } from '@testing-library/react'
import Modal from 'antd/lib/modal'
import ConfigProvider from 'antd/lib/config-provider'
import message from 'antd/lib/message'
import notification from 'antd/lib/notification'
import { afterAll, aroundEach, vi } from 'vitest'

Object.defineProperty(globalThis, 'IS_REACT_ACT_ENVIRONMENT', {
  configurable: true,
  writable: true,
  value: true,
});

const browserGetComputedStyle = window.getComputedStyle.bind(window);
Object.defineProperty(window, 'getComputedStyle', {
  configurable: true,
  value: (element: Element) => browserGetComputedStyle(element),
});

// antd 的 Table/Tabs/Select 依赖这两个浏览器 API，jsdom 未实现
class ResizeObserverShim {
  observe() {}
  unobserve() {}
  disconnect() {}
}

if (!('ResizeObserver' in globalThis)) {
  Object.defineProperty(globalThis, 'ResizeObserver', {
    configurable: true,
    writable: true,
    value: ResizeObserverShim,
  });
}

// Node 26 未传 --localstorage-file 时 jsdom 中 localStorage 可能为 undefined
if (
  typeof globalThis.localStorage === 'undefined' ||
  typeof globalThis.localStorage?.clear !== 'function'
) {
  const store = new Map<string, string>();
  const memoryStorage: Storage = {
    get length() {
      return store.size;
    },
    clear() {
      store.clear();
    },
    getItem(key: string) {
      return store.has(key) ? store.get(key)! : null;
    },
    key(index: number) {
      return Array.from(store.keys())[index] ?? null;
    },
    removeItem(key: string) {
      store.delete(key);
    },
    setItem(key: string, value: string) {
      store.set(key, String(value));
    },
  };
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    writable: true,
    value: memoryStorage,
  });
  Object.defineProperty(window, 'localStorage', {
    configurable: true,
    writable: true,
    value: memoryStorage,
  });
}

// jsdom 未实现 matchMedia，antd 的响应式组件需要它。
// 默认按桌面视口（md 及以上命中）返回，避免移动端分支让侧边栏菜单不渲染。
Object.defineProperty(window, 'matchMedia', {
  configurable: true,
  writable: true,
  value: (query: string) => {
    const minWidth = /min-width:\s*(\d+(?:\.\d+)?)px/.exec(query);
    const maxWidth = /max-width:\s*(\d+(?:\.\d+)?)px/.exec(query);
    const viewportWidth = 1280;
    let matches = true;
    if (minWidth) matches = matches && viewportWidth >= Number(minWidth[1]);
    if (maxWidth) matches = matches && viewportWidth <= Number(maxWidth[1]);
    return {
      matches,
      media: query,
      onchange: null,
      addListener: () => {},
      removeListener: () => {},
      addEventListener: () => {},
      removeEventListener: () => {},
      dispatchEvent: () => false,
    };
  },
});

// 测试环境关闭 antd 动效，避免 @rc-component/motion 的 rAF 动画步进在测试结束后继续驱动 setState。
ConfigProvider.config({
  theme: {
    token: {
      motion: false,
      motionBase: 0,
    },
  },
})

function flushMacrotask(): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, 0))
}

function hasLiveOverlays(): boolean {
  return Boolean(
    document.querySelector(
      '.ant-modal-root, .ant-message-notice, .ant-notification-notice, .ant-modal-wrap'
    )
  )
}

// 关闭并卸载所有静态挂载的 antd 弹层（message / notification / Modal.confirm 等）。
// 这些弹层拥有独立于被测组件树的 React root（挂在 DocumentFragment 或 body 上），
// RTL 的 cleanup() 不会卸载它们；它们的 rAF 倒计时与延迟 setTimeout 会在测试结束后继续调度渲染。
async function settlePortalAndSchedulerWork(): Promise<void> {
  // 若测试遗留了 fake timers，先恢复真实定时器，否则后续宏任务无法推进。
  if (vi.isFakeTimers()) {
    vi.clearAllTimers()
    vi.useRealTimers()
  }

  // 1. 先把测试末尾刚排入宏任务的延迟渲染（如 Modal.confirm 的 setTimeout scheduleRender）结算出来。
  await act(async () => {
    await flushMacrotask()
  })

  // 2. 仅在确实存在弹层时销毁，避免对从未打开过的 message/notification 调用 destroy 反而新建空 holder root。
  if (hasLiveOverlays()) {
    await act(async () => {
      message.destroy()
      notification.destroy()
      Modal.destroyAll()
      await flushMacrotask()
    })
  }

  // 3. 结算 useNotification 的 taskQueue effect（销毁任务经 setState -> effect 提交）及
  //    close 后的延迟 scheduleRender 与 afterClose 里 Promise.resolve().then(() => root.unmount())。
  for (let i = 0; i < 6; i++) {
    await act(async () => {
      await flushMacrotask()
    })
  }
}

// aroundEach 的 runTest 之后阶段在 Vitest 内部严格晚于所有 afterEach（含 RTL 自动注册的 cleanup），
// 因此这里能在 RTL 卸载完测试组件树之后、下一个测试开始之前串行完成弹层与调度收尾。
aroundEach(async (runTest) => {
  try {
    await runTest()
  } finally {
    cleanup()
    await settlePortalAndSchedulerWork()
  }
})

afterAll(async () => {
  // 文件结束时再兜底一次，确保 jsdom window 销毁前所有弹层 root 已卸载、Scheduler 队列已消费完。
  cleanup()
  await settlePortalAndSchedulerWork()
})
