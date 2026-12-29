import { useEffect } from 'react';

export interface WorkbenchShortcutHandlers {
  onSend?: () => void;
  onSave?: () => void;
  onSearch?: () => void;
  onToggleSplit?: () => void;
}

/**
 * 工作台全局快捷键：
 * - Cmd/Ctrl + Enter  发送当前请求
 * - Cmd/Ctrl + S      保存当前接口
 * - Cmd/Ctrl + K      聚焦目录搜索框
 * - Cmd/Ctrl + \      切换上下/左右分屏
 */
export function useWorkbenchShortcuts(handlers: WorkbenchShortcutHandlers) {
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const mod = event.metaKey || event.ctrlKey;
      if (!mod) return;
      const key = event.key.toLowerCase();

      if (key === 'enter' && handlers.onSend) {
        event.preventDefault();
        handlers.onSend();
      } else if (key === 's' && handlers.onSave) {
        event.preventDefault();
        handlers.onSave();
      } else if (key === 'k' && handlers.onSearch) {
        event.preventDefault();
        handlers.onSearch();
      } else if (event.key === '\\' && handlers.onToggleSplit) {
        event.preventDefault();
        handlers.onToggleSplit();
      }
    };

    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [handlers]);
}
