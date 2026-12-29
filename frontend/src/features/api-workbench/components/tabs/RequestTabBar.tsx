import { Dropdown, Tooltip } from 'antd';
import { CloseOutlined, PlusOutlined } from '@ant-design/icons';
import type { WorkbenchTab } from '../../store/types';

export const METHOD_TEXT_COLOR: Record<string, string> = {
  GET: '#059669',
  POST: '#d97706',
  PUT: '#2563eb',
  PATCH: '#7c3aed',
  DELETE: '#dc2626',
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
}: RequestTabBarProps) {
  return (
    <div className="wb-tab-bar" data-testid="wb-request-tab-bar">
      <div className="wb-tab-scroll" role="tablist" aria-label="已打开请求">
        {tabs.map((tab) => {
          const isActive = tab.id === activeTabId;
          const methodColor = METHOD_TEXT_COLOR[tab.method.toUpperCase()] || '#475569';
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
                  {tab.method.slice(0, 3)}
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
      </div>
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
  );
}
