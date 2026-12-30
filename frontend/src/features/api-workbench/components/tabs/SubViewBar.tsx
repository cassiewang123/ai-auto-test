import { useEffect, useRef, useState } from 'react';
import { EditOutlined } from '@ant-design/icons';
import type { SplitDirection, WorkbenchSubView, WorkbenchTab } from '../../store/types';

export interface SubViewBarProps {
  tab: WorkbenchTab;
  groupPath?: string;
  titleValue?: string;
  onTitleChange?: (nextTitle: string) => void;
  splitDirection?: SplitDirection;
  sidebarCollapsed?: boolean;
  onSubViewChange: (view: WorkbenchSubView) => void;
  onToggleSplit?: () => void;
  onToggleSidebar?: () => void;
}

const SUB_VIEW_ITEMS: Array<{
  key: WorkbenchSubView;
  label: string;
}> = [
  { key: 'debug', label: '调试' },
  { key: 'doc', label: '文档' },
  { key: 'cases', label: '用例' },
  { key: 'mock', label: 'Mock' },
  { key: 'history', label: '变更' },
];

export default function SubViewBar({
  tab,
  groupPath,
  titleValue,
  onTitleChange,
  onSubViewChange,
}: SubViewBarProps) {
  const isSavedCase = tab.kind === 'case';
  const items = isSavedCase ? SUB_VIEW_ITEMS : SUB_VIEW_ITEMS.slice(0, 1);
  const breadcrumb = groupPath || (tab.kind === 'draft' ? '临时请求' : '未分组');
  const displayTitle = titleValue ?? tab.title;

  const [editing, setEditing] = useState(false);
  const originalTitleRef = useRef(displayTitle);
  const cancelRef = useRef(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setEditing(false);
    cancelRef.current = false;
  }, [tab.id]);

  useEffect(() => {
    if (editing) {
      inputRef.current?.focus();
      inputRef.current?.select();
    }
  }, [editing]);

  function startEditing() {
    if (!onTitleChange) return;
    originalTitleRef.current = displayTitle;
    cancelRef.current = false;
    setEditing(true);
  }

  function commitEdit() {
    if (!onTitleChange) {
      setEditing(false);
      return;
    }
    const trimmed = displayTitle.trim();
    if (!trimmed) {
      onTitleChange(originalTitleRef.current);
    } else if (trimmed !== displayTitle) {
      onTitleChange(trimmed);
    }
    setEditing(false);
  }

  return (
    <div className="wb-card-header" data-testid="wb-subview-bar">
      <div className="wb-card-header-meta">
        <div className="wb-endpoint-breadcrumb">
          {breadcrumb}
          {tab.isDirty ? ' · 未保存修改' : ''}
        </div>
        {onTitleChange ? (
          editing ? (
            <input
              ref={inputRef}
              type="text"
              className="wb-endpoint-title-input"
              data-testid="wb-endpoint-title-input"
              aria-label="接口名称"
              maxLength={256}
              value={displayTitle}
              onChange={(e) => onTitleChange(e.target.value)}
              onBlur={() => {
                if (cancelRef.current) {
                  cancelRef.current = false;
                  return;
                }
                commitEdit();
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  commitEdit();
                } else if (e.key === 'Escape') {
                  e.preventDefault();
                  cancelRef.current = true;
                  onTitleChange(originalTitleRef.current);
                  setEditing(false);
                }
              }}
            />
          ) : (
            <button
              type="button"
              className="wb-endpoint-title-btn"
              data-testid="wb-endpoint-title-btn"
              title="点击编辑接口名称"
              onClick={startEditing}
            >
              <span className="wb-endpoint-title-text">{displayTitle || '未命名接口'}</span>
              <EditOutlined className="wb-endpoint-title-edit-icon" aria-hidden="true" />
            </button>
          )
        ) : (
          <div className="wb-endpoint-title" title={tab.title}>
            {tab.title}
          </div>
        )}
      </div>

      {items.length > 1 && (
        <div className="wb-subview-items" role="tablist" aria-label="接口视图">
          {items.map((item) => (
            <button
              key={item.key}
              type="button"
              role="tab"
              aria-selected={tab.activeSubView === item.key}
              className={`wb-subview-btn${tab.activeSubView === item.key ? ' is-active' : ''}`}
              data-testid={`wb-subview-${item.key}`}
              onClick={() => onSubViewChange(item.key)}
            >
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
