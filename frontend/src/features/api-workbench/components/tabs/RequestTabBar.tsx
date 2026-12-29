import { Button, Dropdown, Tooltip } from 'antd';
import {
  CloseOutlined,
  ColumnHeightOutlined,
  ColumnWidthOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  PlusOutlined,
} from '@ant-design/icons';
import type { SplitDirection, WorkbenchTab } from '../../store/types';

export const METHOD_TEXT_COLOR: Record<string, string> = {
  GET: '#047857',
  POST: '#b45309',
  PUT: '#1d4ed8',
  PATCH: '#0f766e',
  DELETE: '#b91c1c',
};

export const METHOD_SOFT_BG: Record<string, string> = {
  GET: '#ecfdf5',
  POST: '#fff7ed',
  PUT: '#eff6ff',
  PATCH: '#e6f4f1',
  DELETE: '#fef2f2',
};

export interface RequestTabBarProps {
  tabs: WorkbenchTab[];
  activeTabId: string | null;
  onSelect: (tabId: string) => void;
  onPin: (tabId: string) => void;
  onClose: (tabId: string) => void;
  onCloseOthers: (tabId: string) => void;
  onCloseAll: () => void;
  onNewDraft: () => void;
  sidebarCollapsed?: boolean;
  onToggleSidebar?: () => void;
  splitDirection?: SplitDirection;
  onToggleSplit?: () => void;
  environmentName?: string | null;
}

export default function RequestTabBar({
  tabs,
  activeTabId,
  onSelect,
  onPin,
  onClose,
  onCloseOthers,
  onCloseAll,
  onNewDraft,
  sidebarCollapsed = false,
  onToggleSidebar,
  splitDirection = 'horizontal',
  onToggleSplit,
  environmentName,
}: RequestTabBarProps) {
  return (
    <div className="wb-tab-bar" data-testid="wb-request-tab-bar">
      {onToggleSidebar && (
        <Tooltip title={sidebarCollapsed ? '展开目录树' : '折叠目录树'}>
          <Button
            type="text"
            size="small"
            icon={sidebarCollapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            onClick={onToggleSidebar}
            aria-label={sidebarCollapsed ? '展开目录树' : '折叠目录树'}
          />
        </Tooltip>
      )}

      <div className="wb-tab-scroll" role="tablist" aria-label="已打开请求">
        {tabs.map((tab) => {
          const isActive = tab.id === activeTabId;
          const methodKey = tab.method.toUpperCase();
          const methodColor = METHOD_TEXT_COLOR[methodKey] || '#434a52';
          return (
            <Dropdown
              key={tab.id}
              trigger={['contextMenu']}
              menu={{
                items: [
                  {
                    key: 'pin',
                    label: '固定标签',
                    disabled: !tab.isPreview,
                    onClick: () => onPin(tab.id),
                  },
                  {
                    key: 'close',
                    label: '关闭',
                    onClick: () => onClose(tab.id),
                  },
                  {
                    key: 'closeOthers',
                    label: '关闭其他',
                    disabled: tabs.length <= 1,
                    onClick: () => onCloseOthers(tab.id),
                  },
                  {
                    key: 'closeAll',
                    label: '关闭全部',
                    onClick: onCloseAll,
                  },
                ],
              }}
            >
              <div
                role="tab"
                aria-selected={isActive}
                tabIndex={0}
                data-testid={`wb-tab-${tab.id}`}
                className={`wb-tab${isActive ? ' is-active' : ''}${tab.isPreview ? ' is-preview' : ''}`}
                onClick={() => onSelect(tab.id)}
                onDoubleClick={() => onPin(tab.id)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    onSelect(tab.id);
                  }
                }}
                title={`${tab.method} ${tab.title}${tab.isDirty ? '（未保存）' : ''}`}
              >
                <span className="wb-tab-method" style={{ color: methodColor }}>
                  {methodKey === 'DELETE' ? 'DEL' : methodKey.slice(0, 4)}
                </span>
                <span className="wb-tab-title">{tab.title}</span>
                {tab.isDirty && (
                  <span
                    className="wb-tab-dirty"
                    aria-label="未保存修改"
                    data-testid={`wb-tab-dirty-${tab.id}`}
                  />
                )}
                <button
                  type="button"
                  className="wb-tab-close"
                  aria-label={`关闭 ${tab.title}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onClose(tab.id);
                  }}
                >
                  <CloseOutlined style={{ fontSize: 10 }} />
                </button>
              </div>
            </Dropdown>
          );
        })}

        <Tooltip title="新建临时请求">
          <button
            type="button"
            className="wb-tab-add"
            aria-label="新建临时请求"
            data-testid="wb-new-draft-btn"
            onClick={onNewDraft}
          >
            <PlusOutlined style={{ fontSize: 13 }} />
          </button>
        </Tooltip>
      </div>

      <div className="wb-tab-bar-right">
        {onToggleSplit && (
          <Tooltip
            title={
              splitDirection === 'horizontal'
                ? '切换为上下分屏（⌘\\）'
                : '切换为左右双栏（⌘\\）'
            }
          >
            <Button
              type="text"
              size="small"
              icon={
                splitDirection === 'horizontal' ? (
                  <ColumnHeightOutlined />
                ) : (
                  <ColumnWidthOutlined />
                )
              }
              onClick={onToggleSplit}
              data-testid="wb-toggle-split-btn"
              aria-label="切换分屏方向"
              style={{ color: '#434a52' }}
            >
              {splitDirection === 'horizontal' ? '上下' : '左右'}
            </Button>
          </Tooltip>
        )}

        <div
          className={`wb-env-pill${environmentName ? '' : ' is-empty'}`}
          title={environmentName ? `当前环境：${environmentName}` : '未选择环境'}
        >
          <span className="wb-env-pill-dot" />
          <span>{environmentName || '未选环境'}</span>
        </div>
      </div>
    </div>
  );
}
