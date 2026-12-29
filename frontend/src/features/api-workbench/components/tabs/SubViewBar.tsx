import type { SplitDirection, WorkbenchSubView, WorkbenchTab } from '../../store/types';

export interface SubViewBarProps {
  tab: WorkbenchTab;
  groupPath?: string;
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
  onSubViewChange,
}: SubViewBarProps) {
  const isSavedCase = tab.kind === 'case';
  const items = isSavedCase ? SUB_VIEW_ITEMS : SUB_VIEW_ITEMS.slice(0, 1);
  const breadcrumb = groupPath || (tab.kind === 'draft' ? '临时请求' : '未分组');

  return (
    <div className="wb-card-header" data-testid="wb-subview-bar">
      <div className="wb-card-header-meta">
        <div className="wb-endpoint-breadcrumb">
          {breadcrumb}
          {tab.isDirty ? ' · 未保存修改' : ''}
        </div>
        <div className="wb-endpoint-title" title={tab.title}>
          {tab.title}
        </div>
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
