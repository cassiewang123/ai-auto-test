import { useEffect, useState, type RefObject } from 'react';
import {
  Badge,
  Button,
  Checkbox,
  Dropdown,
  Input,
  Popover,
  Space,
  Tooltip,
  type InputRef,
} from 'antd';
import {
  ApiOutlined,
  FilterOutlined,
  FolderAddOutlined,
  ImportOutlined,
  PlusOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';

export interface TreeFilterValue {
  methods: string[];
  statuses: string[];
  ungroupedOnly: boolean;
}

export interface TreeFilterBarProps {
  searchText: string;
  onSearchChange: (val: string) => void;
  filter: TreeFilterValue;
  onFilterChange: (next: TreeFilterValue) => void;
  searchInputRef?: RefObject<InputRef | null>;
  onNewCase: () => void;
  onNewGroup: () => void;
  onImportCurl: () => void;
  onOpenImport?: () => void;
}

const METHOD_OPTIONS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'];
const STATUS_OPTIONS = [
  { label: '通过', value: 'passed' },
  { label: '失败', value: 'failed' },
  { label: '错误', value: 'error' },
  { label: '未执行', value: 'unexecuted' },
];

export default function TreeFilterBar({
  searchText,
  onSearchChange,
  filter,
  onFilterChange,
  searchInputRef,
  onNewCase,
  onNewGroup,
  onImportCurl,
  onOpenImport,
}: TreeFilterBarProps) {
  const navigate = useNavigate();
  const [localSearch, setLocalSearch] = useState(searchText);

  useEffect(() => {
    setLocalSearch(searchText);
  }, [searchText]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      if (localSearch !== searchText) {
        onSearchChange(localSearch);
      }
    }, 200);
    return () => window.clearTimeout(timer);
  }, [localSearch, onSearchChange, searchText]);

  const activeFilterCount =
    filter.methods.length + filter.statuses.length + (filter.ungroupedOnly ? 1 : 0);

  const filterContent = (
    <div style={{ width: 220, display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div>
        <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>HTTP 方法</div>
        <Checkbox.Group
          options={METHOD_OPTIONS}
          value={filter.methods}
          onChange={(vals) => onFilterChange({ ...filter, methods: vals as string[] })}
        />
      </div>
      <div>
        <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>执行状态</div>
        <Checkbox.Group
          options={STATUS_OPTIONS}
          value={filter.statuses}
          onChange={(vals) => onFilterChange({ ...filter, statuses: vals as string[] })}
        />
      </div>
      <Checkbox
        checked={filter.ungroupedOnly}
        onChange={(e) => onFilterChange({ ...filter, ungroupedOnly: e.target.checked })}
      >
        仅看未分组接口
      </Checkbox>
      {activeFilterCount > 0 && (
        <Button
          size="small"
          type="link"
          style={{ padding: 0, alignSelf: 'flex-start' }}
          onClick={() =>
            onFilterChange({ methods: [], statuses: [], ungroupedOnly: false })
          }
        >
          清空筛选
        </Button>
      )}
    </div>
  );

  return (
    <div className="wb-sidebar-filter">
      <div className="wb-sidebar-filter-row">
        <Input
          ref={searchInputRef}
          size="small"
          allowClear
          prefix={<SearchOutlined style={{ color: '#94a3b8' }} />}
          placeholder="搜索接口 / URL (⌘K)"
          value={localSearch}
          onChange={(e) => setLocalSearch(e.target.value)}
          data-testid="wb-tree-search-input"
        />
        <Popover
          trigger="click"
          placement="bottomRight"
          content={filterContent}
          title="筛选条件"
        >
          <Badge count={activeFilterCount} size="small" offset={[-2, 2]}>
            <Tooltip title="筛选">
              <Button
                size="small"
                icon={<FilterOutlined />}
                data-testid="wb-tree-filter-btn"
                aria-label="筛选接口"
              />
            </Tooltip>
          </Badge>
        </Popover>
        <Dropdown
          trigger={['click']}
          menu={{
            items: [
              {
                key: 'new-case',
                icon: <ApiOutlined />,
                label: '新建接口',
                onClick: onNewCase,
              },
              {
                key: 'new-group',
                icon: <FolderAddOutlined />,
                label: '新建分组',
                onClick: onNewGroup,
              },
              { type: 'divider' },
              {
                key: 'import-curl',
                icon: <ImportOutlined />,
                label: '导入 cURL',
                onClick: onImportCurl,
              },
              {
                key: 'import-page',
                icon: <ImportOutlined />,
                label: '批量导入（OpenAPI / Postman / 文档）',
                onClick: () => (onOpenImport ? onOpenImport() : navigate('/import')),
              },
            ],
          }}
        >
          <Button
            size="small"
            type="primary"
            icon={<PlusOutlined />}
            data-testid="wb-tree-add-btn"
            aria-label="新建"
          />
        </Dropdown>
      </div>
      {activeFilterCount > 0 && (
        <Space size={4} wrap style={{ fontSize: 11, color: '#4f46e5' }}>
          <span>已启用 {activeFilterCount} 项筛选</span>
        </Space>
      )}
    </div>
  );
}
