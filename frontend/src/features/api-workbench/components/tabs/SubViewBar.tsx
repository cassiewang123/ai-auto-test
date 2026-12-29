import { Button, Space, Tooltip } from 'antd';
import {
  BlockOutlined,
  ColumnHeightOutlined,
  ColumnWidthOutlined,
  FileTextOutlined,
  HistoryOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  ThunderboltOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons';
import type { SplitDirection, WorkbenchSubView, WorkbenchTab } from '../../store/types';

export interface SubViewBarProps {
  tab: WorkbenchTab;
  splitDirection: SplitDirection;
  sidebarCollapsed: boolean;
  onSubViewChange: (view: WorkbenchSubView) => void;
  onToggleSplit: () => void;
  onToggleSidebar: () => void;
}

const SUB_VIEW_ITEMS: Array<{
  key: WorkbenchSubView;
  label: string;
  icon: React.ReactNode;
}> = [
  { key: 'debug', label: '调试', icon: <ThunderboltOutlined /> },
  { key: 'doc', label: '文档', icon: <FileTextOutlined /> },
  { key: 'cases', label: '用例', icon: <UnorderedListOutlined /> },
  { key: 'mock', label: 'Mock', icon: <BlockOutlined /> },
  { key: 'history', label: '变更', icon: <HistoryOutlined /> },
];

export default function SubViewBar({
  tab,
  splitDirection,
  sidebarCollapsed,
  onSubViewChange,
  onToggleSplit,
  onToggleSidebar,
}: SubViewBarProps) {
  const isSavedCase = tab.kind === 'case';
  const items = isSavedCase ? SUB_VIEW_ITEMS : SUB_VIEW_ITEMS.slice(0, 1);

  return (
    <div className="wb-subview-bar" data-testid="wb-subview-bar">
      <div className="wb-subview-items">
        <Tooltip title={sidebarCollapsed ? '展开目录树' : '折叠目录树'}>
          <Button
            type="text"
            size="small"
            icon={sidebarCollapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            onClick={onToggleSidebar}
            aria-label={sidebarCollapsed ? '展开目录树' : '折叠目录树'}
          />
        </Tooltip>
        {items.map((item) => (
          <button
            key={item.key}
            type="button"
            className={`wb-subview-btn${tab.activeSubView === item.key ? ' is-active' : ''}`}
            data-testid={`wb-subview-${item.key}`}
            onClick={() => onSubViewChange(item.key)}
          >
            {item.icon}
            <span>{item.label}</span>
          </button>
        ))}
      </div>

      <Space size={8}>
        <span style={{ fontSize: 11, color: '#94a3b8' }}>
          ⌘↵ 发送 · ⌘S 保存 · ⌘K 搜索
        </span>
        <Tooltip
          title={
            splitDirection === 'vertical'
              ? '切换为左右分屏（⌘\\）'
              : '切换为上下分屏（⌘\\）'
          }
        >
          <Button
            type="text"
            size="small"
            icon={
              splitDirection === 'vertical' ? (
                <ColumnWidthOutlined />
              ) : (
                <ColumnHeightOutlined />
              )
            }
            onClick={onToggleSplit}
            data-testid="wb-toggle-split-btn"
            aria-label="切换分屏方向"
          >
            {splitDirection === 'vertical' ? '左右' : '上下'}
          </Button>
        </Tooltip>
      </Space>
    </div>
  );
}
