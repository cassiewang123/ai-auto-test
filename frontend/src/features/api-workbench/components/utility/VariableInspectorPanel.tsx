import { useMemo, useState } from 'react';
import { Button, Empty, Input, Tag, Tooltip, message } from 'antd';
import { CopyOutlined, ReloadOutlined, SearchOutlined } from '@ant-design/icons';
import {
  VARIABLE_SOURCE_LABEL,
  type VariableEntry,
} from '../../../../components/quick-test/useQuickTestVariables';
import { copyTextToClipboard } from '../../../../utils/clipboard';

export interface VariableInspectorPanelProps {
  entries: VariableEntry[];
  extractedVariables?: Array<{ name: string; value: unknown; source?: string }>;
  loading: boolean;
  onReload: () => void;
}

export default function VariableInspectorPanel({
  entries,
  extractedVariables = [],
  loading,
  onReload,
}: VariableInspectorPanelProps) {
  const [search, setSearch] = useState('');
  const kw = search.trim().toLowerCase();

  const filteredExtracted = useMemo(
    () =>
      extractedVariables.filter(
        (v) =>
          !kw ||
          v.name.toLowerCase().includes(kw) ||
          String(v.value ?? '').toLowerCase().includes(kw)
      ),
    [extractedVariables, kw]
  );

  const grouped = useMemo(() => {
    const map: Record<string, VariableEntry[]> = {
      environment: [],
      global: [],
      page: [],
    };
    for (const e of entries) {
      if (kw && !e.name.toLowerCase().includes(kw) && !e.value.toLowerCase().includes(kw)) {
        continue;
      }
      map[e.source]?.push(e);
    }
    return map;
  }, [entries, kw]);

  async function copyVar(name: string) {
    try {
      await copyTextToClipboard(`{{${name}}}`);
      message.success(`已复制 {{${name}}}`);
    } catch {
      message.error('复制失败');
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div style={{ display: 'flex', gap: 6 }}>
        <Input
          size="small"
          allowClear
          prefix={<SearchOutlined style={{ color: '#94a3b8' }} />}
          placeholder="搜索变量..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <Tooltip title="刷新全局变量">
          <Button
            size="small"
            icon={<ReloadOutlined spin={loading} />}
            onClick={onReload}
          />
        </Tooltip>
      </div>

      {filteredExtracted.length > 0 && (
        <div>
          <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>
            本次提取 ({filteredExtracted.length})
          </div>
          {filteredExtracted.map((item) => (
            <div
              key={item.name}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 6,
                padding: '4px 0',
                borderBottom: '1px dashed #e2e8f0',
                fontSize: 12,
              }}
            >
              <code style={{ color: '#7c3aed', flex: 'none' }}>{item.name}</code>
              <span
                style={{
                  flex: 1,
                  minWidth: 0,
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                  color: '#475569',
                }}
              >
                {typeof item.value === 'object' ? JSON.stringify(item.value) : String(item.value ?? '')}
              </span>
              <Button
                size="small"
                type="text"
                icon={<CopyOutlined />}
                onClick={() => void copyVar(item.name)}
              />
            </div>
          ))}
        </div>
      )}

      {(['environment', 'global'] as const).map((source) => {
        const list = grouped[source] ?? [];
        return (
          <div key={source}>
            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>
              {VARIABLE_SOURCE_LABEL[source]} ({list.length})
            </div>
            {list.length === 0 ? (
              <div style={{ fontSize: 12, color: '#94a3b8' }}>暂无</div>
            ) : (
              list.map((entry) => (
                <div
                  key={`${entry.source}-${entry.name}`}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 6,
                    padding: '4px 0',
                    borderBottom: '1px dashed #f1f5f9',
                    fontSize: 12,
                    opacity: entry.overridden ? 0.5 : 1,
                  }}
                >
                  <code style={{ color: entry.referenceable ? '#4338ca' : '#9a3412', flex: 'none' }}>
                    {entry.name}
                  </code>
                  <span
                    style={{
                      flex: 1,
                      minWidth: 0,
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                      color: '#475569',
                      textDecoration: entry.overridden ? 'line-through' : undefined,
                    }}
                    title={entry.value}
                  >
                    {entry.value || '(空)'}
                  </span>
                  {entry.overridden && (
                    <Tag style={{ margin: 0, fontSize: 10 }}>已覆盖</Tag>
                  )}
                  {entry.referenceable && (
                    <Button
                      size="small"
                      type="text"
                      icon={<CopyOutlined />}
                      onClick={() => void copyVar(entry.name)}
                    />
                  )}
                </div>
              ))
            )}
          </div>
        );
      })}

      {entries.length === 0 && filteredExtracted.length === 0 && (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无可用变量" />
      )}
    </div>
  );
}
