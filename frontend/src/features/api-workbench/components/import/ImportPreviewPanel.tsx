import { useMemo, useState, type Key } from 'react';
import { Button, Empty, Input, Select, Spin, Table, Tooltip } from 'antd';
import {
  CheckOutlined,
  EditOutlined,
  SearchOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import {
  IMPORT_METHOD_COLOR,
  IMPORT_SOURCE_MAP,
  normalizePathSignature,
  type ImportSourceKey,
  type PreviewEndpointRow,
} from './importSourceMeta';

export interface ImportPreviewPanelProps {
  source: ImportSourceKey;
  hasPreviewed: boolean;
  loading: boolean;
  importing: boolean;
  rows: PreviewEndpointRow[];
  selectedKeys: Key[];
  onSelectedKeysChange: (keys: Key[]) => void;
  onImport: () => void;
  onUpdateRow: (index: number, patch: { title?: string; group_path?: string; url?: string }) => void;
  existingSignatures: Set<string>;
  targetProjectName?: string;
  targetGroupPath?: string;
  filteredOutCount?: number;
  warnings?: string[];
  unresolvedVariables?: string[];
  uploadCount?: number;
  fileTypeLabel?: string;
}

function formatJsonPreview(value: unknown): string {
  if (value === undefined || value === null) return '—';
  if (typeof value === 'string') return value || '—';
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

export default function ImportPreviewPanel({
  source,
  hasPreviewed,
  loading,
  importing,
  rows,
  selectedKeys,
  onSelectedKeysChange,
  onImport,
  onUpdateRow,
  existingSignatures,
  targetProjectName,
  targetGroupPath,
  filteredOutCount = 0,
  warnings = [],
  unresolvedVariables = [],
  uploadCount = 0,
  fileTypeLabel,
}: ImportPreviewPanelProps) {
  const [searchText, setSearchText] = useState('');
  const [methodFilter, setMethodFilter] = useState<string | null>(null);
  const [groupFilter, setGroupFilter] = useState<string>('__all__');
  const [expandedRowKeys, setExpandedRowKeys] = useState<Key[]>([]);

  const sourceMeta = IMPORT_SOURCE_MAP[source];

  const duplicateIndices = useMemo(() => {
    const set = new Set<number>();
    if (existingSignatures.size === 0) return set;
    for (const row of rows) {
      if (existingSignatures.has(normalizePathSignature(row.method, row.url))) {
        set.add(row.index);
      }
    }
    return set;
  }, [existingSignatures, rows]);

  const methodCounts = useMemo(() => {
    const map: Record<string, number> = {};
    for (const row of rows) {
      map[row.method] = (map[row.method] || 0) + 1;
    }
    return map;
  }, [rows]);

  const groupOptions = useMemo(() => {
    const unique = Array.from(new Set(rows.map((r) => r.groupPath || '未分组'))).sort();
    return [
      { value: '__all__', label: '全部分组' },
      ...unique.map((g) => ({ value: g, label: g })),
    ];
  }, [rows]);

  const filteredRows = useMemo(() => {
    const kw = searchText.trim().toLowerCase();
    return rows.filter((row) => {
      if (methodFilter && row.method !== methodFilter) return false;
      if (groupFilter !== '__all__') {
        const g = row.groupPath || '未分组';
        if (g !== groupFilter) return false;
      }
      if (kw) {
        const hay = `${row.title} ${row.url} ${row.groupPath} ${row.sourceInfo || ''}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [groupFilter, methodFilter, rows, searchText]);

  const hasFilter = Boolean(searchText.trim()) || Boolean(methodFilter) || groupFilter !== '__all__';

  function handleResetFilters() {
    setSearchText('');
    setMethodFilter(null);
    setGroupFilter('__all__');
  }

  function handleExcludeDuplicates() {
    if (duplicateIndices.size === 0) return;
    const next = selectedKeys.filter((k) => !duplicateIndices.has(Number(k)));
    onSelectedKeysChange(next);
  }

  function toggleExpandRow(index: number) {
    setExpandedRowKeys((prev) =>
      prev.includes(index) ? prev.filter((k) => k !== index) : [...prev, index]
    );
  }

  if (loading) {
    return (
      <div
        className="imp-preview-card"
        style={{ alignItems: 'center', justifyContent: 'center', padding: 48 }}
      >
        <Spin size="large" />
        <span style={{ marginTop: 12, fontSize: 13, color: '#56606b' }}>
          正在解析{sourceMeta.label.replace(/^从\s*/, '')}...
        </span>
      </div>
    );
  }

  if (!hasPreviewed) {
    return (
      <div className="imp-preview-card" data-testid="imp-readiness-panel">
        <div className="imp-readiness">
          <div className="imp-readiness-head">
            <h2 className="imp-readiness-title">{sourceMeta.headline}</h2>
            <p className="imp-readiness-desc">{sourceMeta.summary}</p>
          </div>

          <div className="imp-readiness-target">
            <span>
              导入目标：<strong>{targetProjectName || '未指定项目（公共）'}</strong>
            </span>
            <span>
              根分组：<strong>{targetGroupPath || '按来源默认分组'}</strong>
            </span>
          </div>

          <div className="imp-readiness-list">
            {sourceMeta.steps.map((step) => (
              <div className="imp-readiness-item" key={step.title}>
                <div className="imp-readiness-item-title">{step.title}</div>
                <div className="imp-readiness-item-text">{step.text}</div>
              </div>
            ))}
            <div className="imp-readiness-item">
              <div className="imp-readiness-item-title">将提取字段</div>
              <div className="imp-readiness-item-text">{sourceMeta.extracts}</div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  const warningLines: string[] = [];
  if (unresolvedVariables.length > 0) {
    warningLines.push(
      `缺失变量（${unresolvedVariables.length}）：${unresolvedVariables.join('、')}，导入后请在「变量」面板补全。`
    );
  }
  if (uploadCount > 0) {
    warningLines.push(`包含 ${uploadCount} 个文件上传请求，导入后需手动补选文件路径。`);
  }
  if (warnings.length > 0) {
    warningLines.push(...warnings);
  }

  const selectedCount = selectedKeys.length;
  const duplicateSelectedCount = selectedKeys.filter((k) =>
    duplicateIndices.has(Number(k))
  ).length;

  return (
    <div className="imp-preview-card" data-testid="imp-preview-panel">
      <div className="imp-preview-header">
        <div className="imp-preview-summary">
          <span>
            解析 <strong>{rows.length}</strong> 个
          </span>
          <span aria-hidden="true" style={{ color: '#c8d1da' }}>
            ·
          </span>
          <span>
            已选 <strong>{selectedCount}</strong> 个
          </span>
          {hasFilter && (
            <span className="imp-pill">当前显示 {filteredRows.length} 个</span>
          )}
          {fileTypeLabel && (
            <span className="imp-pill imp-pill--teal">{fileTypeLabel.toUpperCase()}</span>
          )}
          {filteredOutCount > 0 && (
            <span className="imp-pill" data-testid="imp-filtered-out-badge">
              已过滤 {filteredOutCount} 条静态资源
            </span>
          )}
          {duplicateIndices.size > 0 && (
            <span className="imp-pill imp-pill--warn" data-testid="imp-duplicate-badge">
              发现 {duplicateIndices.size} 个重复
            </span>
          )}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          {duplicateSelectedCount > 0 && (
            <Button
              size="small"
              onClick={handleExcludeDuplicates}
              data-testid="imp-exclude-duplicates-btn"
            >
              排除已存在 ({duplicateSelectedCount})
            </Button>
          )}
          <Button
            type="primary"
            icon={<ThunderboltOutlined />}
            loading={importing}
            disabled={selectedCount === 0}
            onClick={onImport}
          >
            导入选中的 {selectedCount} 个接口
          </Button>
        </div>
      </div>

      {warningLines.length > 0 && (
        <div className="imp-preview-warnings">
          {warningLines.map((line, idx) => (
            <div key={idx}>{line}</div>
          ))}
        </div>
      )}

      {rows.length > 0 && (
        <div className="imp-filter-bar">
          <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
            <Input
              size="small"
              allowClear
              prefix={<SearchOutlined style={{ color: '#94a3b8' }} />}
              placeholder="搜索标题 / URL / 分组"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
              style={{ width: 200 }}
              aria-label="筛选预览接口"
            />
            {groupOptions.length > 2 && (
              <Select
                size="small"
                value={groupFilter}
                onChange={setGroupFilter}
                options={groupOptions}
                style={{ width: 160 }}
                aria-label="按分组筛选预览"
              />
            )}
            <div className="imp-method-chips" role="group" aria-label="按方法筛选">
              {Object.entries(methodCounts).map(([method, count]) => {
                const active = methodFilter === method;
                return (
                  <button
                    key={method}
                    type="button"
                    className={`imp-method-chip${active ? ' is-active' : ''}`}
                    onClick={() => setMethodFilter(active ? null : method)}
                  >
                    <span>{method}</span>
                    <span>{count}</span>
                  </button>
                );
              })}
            </div>
          </div>
          {hasFilter && filteredRows.length > 0 && (
            <Button size="small" type="link" onClick={handleResetFilters} style={{ paddingInline: 4 }}>
              重置筛选
            </Button>
          )}
        </div>
      )}

      {rows.length === 0 ? (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="未解析到接口，请检查左侧输入条件或筛选参数"
          style={{ padding: '48px 16px' }}
        />
      ) : filteredRows.length === 0 ? (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="当前筛选条件下没有匹配接口"
          style={{ padding: '40px 16px' }}
        >
          <Button size="small" onClick={handleResetFilters}>
            重置筛选
          </Button>
        </Empty>
      ) : (
        <Table<PreviewEndpointRow>
          size="small"
          rowKey="index"
          dataSource={filteredRows}
          scroll={{ x: 680 }}
          pagination={{ pageSize: 50, showTotal: (t) => `共 ${t} 条` }}
          rowSelection={{
            selectedRowKeys: selectedKeys,
            preserveSelectedRowKeys: true,
            onChange: onSelectedKeysChange,
          }}
          expandable={{
            expandedRowKeys,
            onExpandedRowsChange: (keys) => setExpandedRowKeys([...keys]),
            showExpandColumn: false,
            expandedRowRender: (record) => (
              <div className="imp-inline-editor" data-testid={`imp-inline-editor-${record.index}`}>
                <div className="imp-inline-fields">
                  <div className="imp-field">
                    <label className="imp-field-label" htmlFor={`imp-edit-title-${record.index}`}>
                      接口标题
                    </label>
                    <Input
                      id={`imp-edit-title-${record.index}`}
                      size="small"
                      value={record.title}
                      onChange={(e) => onUpdateRow(record.index, { title: e.target.value })}
                    />
                  </div>
                  <div className="imp-field">
                    <label className="imp-field-label" htmlFor={`imp-edit-group-${record.index}`}>
                      所属分组
                    </label>
                    <Input
                      id={`imp-edit-group-${record.index}`}
                      size="small"
                      placeholder="留空为未分组"
                      value={record.groupPath}
                      onChange={(e) => onUpdateRow(record.index, { group_path: e.target.value })}
                    />
                  </div>
                  <div className="imp-field">
                    <label className="imp-field-label" htmlFor={`imp-edit-url-${record.index}`}>
                      请求 URL
                    </label>
                    <Input
                      id={`imp-edit-url-${record.index}`}
                      size="small"
                      value={record.url}
                      onChange={(e) => onUpdateRow(record.index, { url: e.target.value })}
                    />
                  </div>
                </div>

                <div className="imp-inline-json-grid">
                  <div className="imp-inline-json-box">
                    <div className="imp-inline-json-title">Headers</div>
                    <pre className="imp-inline-json-pre">{formatJsonPreview(record.headers)}</pre>
                  </div>
                  <div className="imp-inline-json-box">
                    <div className="imp-inline-json-title">Params</div>
                    <pre className="imp-inline-json-pre">{formatJsonPreview(record.params)}</pre>
                  </div>
                  <div className="imp-inline-json-box">
                    <div className="imp-inline-json-title">Body</div>
                    <pre className="imp-inline-json-pre">{formatJsonPreview(record.body)}</pre>
                  </div>
                  {record.assertions && record.assertions.length > 0 && (
                    <div className="imp-inline-json-box">
                      <div className="imp-inline-json-title">默认断言</div>
                      <pre className="imp-inline-json-pre">
                        {formatJsonPreview(record.assertions)}
                      </pre>
                    </div>
                  )}
                </div>

                {(record.secondaryUrl || record.sourceInfo) && (
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px 16px', fontSize: 12, color: '#56606b' }}>
                    {record.secondaryUrl && (
                      <span>完整 URL：<code>{record.secondaryUrl}</code></span>
                    )}
                    {record.sourceInfo && <span>来源：{record.sourceInfo}</span>}
                  </div>
                )}

                <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                  <Button
                    size="small"
                    icon={<CheckOutlined />}
                    onClick={() => toggleExpandRow(record.index)}
                  >
                    收起编辑
                  </Button>
                </div>
              </div>
            ),
          }}
          columns={[
            {
              title: '方法',
              dataIndex: 'method',
              width: 72,
              render: (m: string) => (
                <span
                  className="imp-method-text"
                  style={{ color: IMPORT_METHOD_COLOR[m] || '#334155' }}
                >
                  {m}
                </span>
              ),
            },
            {
              title: '名称',
              dataIndex: 'title',
              width: 210,
              ellipsis: true,
              render: (_: string, record) => (
                <div className="imp-row-title-cell">
                  <span className="imp-row-title-text" title={record.title}>
                    {record.title}
                  </span>
                  {duplicateIndices.has(record.index) && (
                    <span className="imp-pill imp-pill--warn">已存在</span>
                  )}
                  {record.hasUpload && (
                    <span className="imp-pill imp-pill--warn">需文件</span>
                  )}
                </div>
              ),
            },
            {
              title: 'URL',
              dataIndex: 'url',
              ellipsis: true,
              render: (u: string) => (
                <Tooltip title={u}>
                  <span className="imp-row-url">{u}</span>
                </Tooltip>
              ),
            },
            {
              title: '分组',
              dataIndex: 'groupPath',
              width: 140,
              ellipsis: true,
              render: (g: string) => (
                <span style={{ fontSize: 12.5, color: g ? '#434a52' : '#8a94a0' }}>
                  {g || '未分组'}
                </span>
              ),
            },
            {
              title: '附加',
              width: 96,
              render: (_: unknown, record) => {
                const bits: string[] = [];
                if (record.responseStatus) bits.push(String(record.responseStatus));
                if (record.body) bits.push('Body');
                if (record.variables && record.variables.length > 0) {
                  bits.push(`${record.variables.length}变量`);
                }
                return (
                  <span style={{ fontSize: 12, color: '#56606b' }}>
                    {bits.length > 0 ? bits.join(' · ') : '—'}
                  </span>
                );
              },
            },
            {
              title: '操作',
              width: 68,
              align: 'right',
              render: (_: unknown, record) => {
                const expanded = expandedRowKeys.includes(record.index);
                return (
                  <Button
                    type="link"
                    size="small"
                    icon={<EditOutlined />}
                    style={{ paddingInline: 4, color: expanded ? '#18181b' : '#0f766e' }}
                    aria-label={expanded ? `收起 ${record.title}` : `编辑 ${record.title}`}
                    onClick={() => toggleExpandRow(record.index)}
                  >
                    {expanded ? '收起' : '编辑'}
                  </Button>
                );
              },
            },
          ]}
        />
      )}
    </div>
  );
}
