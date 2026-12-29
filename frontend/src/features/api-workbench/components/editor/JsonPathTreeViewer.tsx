import { useMemo, useState } from 'react';
import { Button, Input, Tooltip, message } from 'antd';
import {
  CaretDownOutlined,
  CaretRightOutlined,
  CopyOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import { copyTextToClipboard } from '../../../../utils/clipboard';
import { buildJsonPath } from '../../utils/jsonPathPicker';

export interface JsonPathTreeViewerProps {
  data: unknown;
  onAddAssertion?: (jsonPath: string, value: unknown) => void;
  onAddExtract?: (jsonPath: string, value: unknown) => void;
}

function renderPrimitive(value: unknown): React.ReactNode {
  if (value === null) return <span style={{ color: '#94a3b8' }}>null</span>;
  if (typeof value === 'boolean') {
    return <span style={{ color: '#7c3aed' }}>{String(value)}</span>;
  }
  if (typeof value === 'number') {
    return <span style={{ color: '#0891b2' }}>{value}</span>;
  }
  return <span style={{ color: '#047857' }}>{JSON.stringify(String(value))}</span>;
}

function matchesSearch(keyLabel: string, value: unknown, keyword: string): boolean {
  if (!keyword) return true;
  if (keyLabel.toLowerCase().includes(keyword)) return true;
  if (value === null || value === undefined) {
    return String(value).toLowerCase().includes(keyword);
  }
  if (typeof value !== 'object') {
    return String(value).toLowerCase().includes(keyword);
  }
  try {
    return JSON.stringify(value).toLowerCase().includes(keyword);
  } catch {
    return false;
  }
}

interface NodeProps {
  label?: string;
  value: unknown;
  segments: Array<string | number>;
  depth: number;
  search: string;
  collapsedMap: Record<string, boolean>;
  onToggle: (path: string) => void;
  onAddAssertion?: (jsonPath: string, value: unknown) => void;
  onAddExtract?: (jsonPath: string, value: unknown) => void;
}

function JsonNode({
  label,
  value,
  segments,
  depth,
  search,
  collapsedMap,
  onToggle,
  onAddAssertion,
  onAddExtract,
}: NodeProps) {
  const path = buildJsonPath(segments);
  const isContainer = value !== null && typeof value === 'object';
  const isArray = Array.isArray(value);
  const defaultCollapsed = depth >= 2 && !search;
  const collapsed = collapsedMap[path] ?? defaultCollapsed;

  if (search && !matchesSearch(label ?? '', value, search)) {
    return null;
  }

  const copyPath = async () => {
    try {
      await copyTextToClipboard(path);
      message.success(`已复制路径：${path}`);
    } catch {
      message.error('复制失败');
    }
  };

  const actions = (
    <span className="wb-json-node-actions">
      {onAddAssertion && (
        <Tooltip title={`添加断言：${path}`}>
          <Button
            size="small"
            type="link"
            style={{ padding: '0 4px', height: 20, fontSize: 11 }}
            data-testid={`wb-pick-assert-${path}`}
            onClick={(e) => {
              e.stopPropagation();
              onAddAssertion(path, value);
            }}
          >
            + 断言
          </Button>
        </Tooltip>
      )}
      {onAddExtract && (
        <Tooltip title={`提取变量：${path}`}>
          <Button
            size="small"
            type="link"
            style={{ padding: '0 4px', height: 20, fontSize: 11 }}
            data-testid={`wb-pick-extract-${path}`}
            onClick={(e) => {
              e.stopPropagation();
              onAddExtract(path, value);
            }}
          >
            + 提取
          </Button>
        </Tooltip>
      )}
      <Tooltip title="复制 JSONPath">
        <Button
          size="small"
          type="text"
          icon={<CopyOutlined style={{ fontSize: 11 }} />}
          style={{ width: 20, height: 20, padding: 0 }}
          onClick={(e) => {
            e.stopPropagation();
            void copyPath();
          }}
        />
      </Tooltip>
    </span>
  );

  if (!isContainer) {
    return (
      <div
        className="wb-json-node-row"
        style={{ paddingLeft: depth * 16 + 18 }}
        data-testid={`wb-json-leaf-${path}`}
      >
        {label !== undefined && (
          <>
            <span style={{ color: '#1e3a8a', fontWeight: 500 }}>{label}</span>
            <span style={{ color: '#64748b' }}>:</span>
          </>
        )}
        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>
          {renderPrimitive(value)}
        </span>
        {actions}
      </div>
    );
  }

  const entries = isArray
    ? value.map((item, idx) => [String(idx), item, idx] as const)
    : Object.entries(value as Record<string, unknown>).map(
        ([k, v]) => [k, v, k] as const
      );

  const summary = isArray ? `Array(${entries.length})` : `Object(${entries.length})`;

  return (
    <div>
      <div
        className="wb-json-node-row"
        style={{ paddingLeft: depth * 16, cursor: 'pointer' }}
        onClick={() => onToggle(path)}
      >
        <span style={{ width: 14, display: 'inline-flex', color: '#64748b' }}>
          {collapsed ? <CaretRightOutlined /> : <CaretDownOutlined />}
        </span>
        {label !== undefined && (
          <>
            <span style={{ color: '#1e3a8a', fontWeight: 500 }}>{label}</span>
            <span style={{ color: '#64748b' }}>:</span>
          </>
        )}
        <span style={{ color: '#64748b', fontSize: 11.5 }}>
          {isArray ? '[' : '{'} {summary} {collapsed ? (isArray ? ']' : '}') : ''}
        </span>
        {actions}
      </div>
      {!collapsed && (
        <div>
          {entries.map(([k, v, seg]) => (
            <JsonNode
              key={`${path}-${k}`}
              label={isArray ? `[${k}]` : k}
              value={v}
              segments={[...segments, seg]}
              depth={depth + 1}
              search={search}
              collapsedMap={collapsedMap}
              onToggle={onToggle}
              onAddAssertion={onAddAssertion}
              onAddExtract={onAddExtract}
            />
          ))}
          <div style={{ paddingLeft: depth * 16 + 18, color: '#64748b' }}>
            {isArray ? ']' : '}'}
          </div>
        </div>
      )}
    </div>
  );
}

export default function JsonPathTreeViewer({
  data,
  onAddAssertion,
  onAddExtract,
}: JsonPathTreeViewerProps) {
  const [search, setSearch] = useState('');
  const [collapsedMap, setCollapsedMap] = useState<Record<string, boolean>>({});
  const normalizedSearch = useMemo(() => search.trim().toLowerCase(), [search]);

  const toggle = (path: string) => {
    setCollapsedMap((prev) => {
      const current = prev[path];
      const depth = (path.match(/\.|\[/g) ?? []).length;
      const effective = current ?? depth >= 2;
      return { ...prev, [path]: !effective };
    });
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      <Input
        size="small"
        allowClear
        prefix={<SearchOutlined style={{ color: '#94a3b8' }} />}
        placeholder="搜索字段名或值..."
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        style={{ maxWidth: 280 }}
      />
      <div className="wb-json-tree" data-testid="wb-json-tree">
        <JsonNode
          value={data}
          segments={[]}
          depth={0}
          search={normalizedSearch}
          collapsedMap={collapsedMap}
          onToggle={toggle}
          onAddAssertion={onAddAssertion}
          onAddExtract={onAddExtract}
        />
      </div>
    </div>
  );
}
