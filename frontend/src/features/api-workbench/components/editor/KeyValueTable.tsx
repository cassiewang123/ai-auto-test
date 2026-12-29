import { useMemo, useState } from 'react';
import { AutoComplete, Button, Checkbox, Input, Segmented, Space } from 'antd';
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { buildVariableSuggestions } from '../../../../utils/variableSuggestions';
import type { KeyValueDraftRow } from '../../store/types';
import { createKeyValueDraftRow } from '../../utils/draftMapper';

export interface KeyValueTableProps {
  rows: KeyValueDraftRow[];
  onChange: (rows: KeyValueDraftRow[]) => void;
  keyPlaceholder?: string;
  valuePlaceholder?: string;
  keySuggestions?: string[];
  variableNames?: string[];
  showDescription?: boolean;
  addButtonText?: string;
  bulkSeparator?: ':' | '=';
  'data-testid'?: string;
}

function rowsToBulkText(rows: KeyValueDraftRow[], sep: ':' | '='): string {
  return rows
    .filter((r) => r.key.trim() || r.value)
    .map((r) => `${r.enabled ? '' : '// '}${r.key}${sep}${r.value}`)
    .join('\n');
}

function bulkTextToRows(text: string, sep: ':' | '='): KeyValueDraftRow[] {
  const lines = text.split(/\r?\n/);
  const result: KeyValueDraftRow[] = [];
  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (!trimmed) continue;
    let enabled = true;
    let content = trimmed;
    if (content.startsWith('//') || content.startsWith('#')) {
      enabled = false;
      content = content.replace(/^(\/\/|#)\s*/, '');
    }
    const idx = content.indexOf(sep);
    if (idx < 0) {
      result.push(createKeyValueDraftRow(content.trim(), '', enabled));
    } else {
      result.push(
        createKeyValueDraftRow(
          content.slice(0, idx).trim(),
          content.slice(idx + 1).trim(),
          enabled
        )
      );
    }
  }
  return result;
}

export default function KeyValueTable({
  rows,
  onChange,
  keyPlaceholder = '参数名',
  valuePlaceholder = '参数值（支持 {{变量}}）',
  keySuggestions = [],
  variableNames = [],
  showDescription = true,
  addButtonText = '添加行',
  bulkSeparator = ':',
  'data-testid': testId,
}: KeyValueTableProps) {
  const [mode, setMode] = useState<'table' | 'bulk'>('table');
  const [bulkText, setBulkText] = useState('');

  const keyOptions = useMemo(
    () => keySuggestions.map((k) => ({ value: k })),
    [keySuggestions]
  );

  function switchMode(next: 'table' | 'bulk') {
    if (next === 'bulk') {
      setBulkText(rowsToBulkText(rows, bulkSeparator));
      setMode('bulk');
    } else {
      onChange(bulkTextToRows(bulkText, bulkSeparator));
      setMode('table');
    }
  }

  function updateRow(id: string, patch: Partial<KeyValueDraftRow>) {
    onChange(rows.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  }

  function removeRow(id: string) {
    onChange(rows.filter((r) => r.id !== id));
  }

  function addRow() {
    onChange([...rows, createKeyValueDraftRow('', '', true)]);
  }

  return (
    <div data-testid={testId} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <Space size={8}>
          <Button size="small" icon={<PlusOutlined />} onClick={addRow}>
            {addButtonText}
          </Button>
          <span style={{ fontSize: 12, color: '#64748b' }}>
            共 {rows.filter((r) => r.enabled && r.key.trim()).length} 项启用
          </span>
        </Space>
        <Segmented
          size="small"
          value={mode}
          onChange={(v) => switchMode(v as 'table' | 'bulk')}
          options={[
            { label: '表格', value: 'table' },
            { label: '批量文本', value: 'bulk' },
          ]}
        />
      </div>

      {mode === 'bulk' ? (
        <div>
          <div style={{ fontSize: 11.5, color: '#64748b', marginBottom: 4 }}>
            每行一条，格式：<code>key{bulkSeparator}value</code>，行首加 <code>{'//'}</code> 表示禁用。
          </div>
          <Input.TextArea
            rows={7}
            value={bulkText}
            onChange={(e) => setBulkText(e.target.value)}
            style={{
              fontFamily: "'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace",
              fontSize: 12.5,
            }}
            placeholder={`Accept${bulkSeparator}application/json\n// X-Disabled${bulkSeparator}1`}
          />
        </div>
      ) : (
        <div className="wb-kv-table">
          {rows.map((row) => {
            const suggestions =
              variableNames.length > 0
                ? buildVariableSuggestions(row.value, variableNames)
                : [];
            return (
              <div
                key={row.id}
                className={`wb-kv-row${showDescription ? '' : ' wb-kv-row--no-desc'}`}
              >
                <Checkbox
                  checked={row.enabled}
                  onChange={(e) => updateRow(row.id, { enabled: e.target.checked })}
                  aria-label="启用该行"
                />
                {keyOptions.length > 0 ? (
                  <AutoComplete
                    size="small"
                    value={row.key}
                    options={keyOptions}
                    filterOption={(inputValue, option) =>
                      String(option?.value ?? '')
                        .toLowerCase()
                        .includes(inputValue.toLowerCase())
                    }
                    onChange={(v) => updateRow(row.id, { key: v })}
                    placeholder={keyPlaceholder}
                  />
                ) : (
                  <Input
                    size="small"
                    value={row.key}
                    onChange={(e) => updateRow(row.id, { key: e.target.value })}
                    placeholder={keyPlaceholder}
                  />
                )}
                {variableNames.length > 0 ? (
                  <AutoComplete
                    size="small"
                    value={row.value}
                    options={suggestions}
                    onChange={(v) => updateRow(row.id, { value: v })}
                    onSelect={(v) => updateRow(row.id, { value: v })}
                    placeholder={valuePlaceholder}
                  />
                ) : (
                  <Input
                    size="small"
                    value={row.value}
                    onChange={(e) => updateRow(row.id, { value: e.target.value })}
                    placeholder={valuePlaceholder}
                  />
                )}
                {showDescription && (
                  <Input
                    size="small"
                    value={row.description ?? ''}
                    onChange={(e) => updateRow(row.id, { description: e.target.value })}
                    placeholder="备注（可选）"
                  />
                )}
                <Button
                  type="text"
                  size="small"
                  danger
                  icon={<DeleteOutlined />}
                  onClick={() => removeRow(row.id)}
                  aria-label="删除行"
                />
              </div>
            );
          })}
          {rows.length === 0 && (
            <div style={{ color: '#94a3b8', fontSize: 12, padding: '8px 0' }}>
              暂无参数，点击「{addButtonText}」开始添加。
            </div>
          )}
        </div>
      )}
    </div>
  );
}
