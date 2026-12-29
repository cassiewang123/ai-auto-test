import { AutoComplete, Button, Checkbox, Input, Select, Space, Tag } from 'antd';
import { DeleteOutlined, PlusOutlined, UploadOutlined } from '@ant-design/icons';
import { buildVariableSuggestions } from '../../../../utils/variableSuggestions';
import { formatByteSize } from '../../../../utils/httpResponse';
import type { FormDataFieldRow } from '../../store/types';
import { createFormDataFieldRow } from '../../utils/draftMapper';

export interface FormDataEditorProps {
  rows: FormDataFieldRow[];
  onChange: (rows: FormDataFieldRow[]) => void;
  variableNames?: string[];
}

export default function FormDataEditor({
  rows,
  onChange,
  variableNames = [],
}: FormDataEditorProps) {
  function updateRow(id: string, patch: Partial<FormDataFieldRow>) {
    onChange(rows.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  }

  function removeRow(id: string) {
    onChange(rows.filter((r) => r.id !== id));
  }

  function addRow(fieldType: 'text' | 'file') {
    onChange([...rows, createFormDataFieldRow({ fieldType, key: fieldType === 'file' ? 'file' : '' })]);
  }

  return (
    <div
      data-testid="wb-form-data-editor"
      style={{ display: 'flex', flexDirection: 'column', gap: 8 }}
    >
      <Space size={8} wrap>
        <Button size="small" icon={<PlusOutlined />} onClick={() => addRow('text')}>
          添加文本字段
        </Button>
        <Button size="small" icon={<UploadOutlined />} onClick={() => addRow('file')}>
          添加文件字段
        </Button>
        <span style={{ fontSize: 12, color: '#64748b' }}>
          发送时自动由后端生成 <code>multipart/form-data</code> boundary
        </span>
      </Space>

      <div className="wb-kv-table">
        {rows.map((row) => {
          const suggestions =
            variableNames.length > 0
              ? buildVariableSuggestions(row.value, variableNames)
              : [];
          return (
            <div key={row.id} className="wb-kv-row wb-kv-row--formdata">
              <Checkbox
                checked={row.enabled}
                onChange={(e) => updateRow(row.id, { enabled: e.target.checked })}
                aria-label="启用字段"
              />
              <Input
                size="small"
                value={row.key}
                onChange={(e) => updateRow(row.id, { key: e.target.value })}
                placeholder="字段名"
              />
              <Select
                size="small"
                value={row.fieldType}
                onChange={(fieldType: 'text' | 'file') =>
                  updateRow(row.id, {
                    fieldType,
                    ...(fieldType === 'text' ? { file: undefined, savedFile: undefined } : {}),
                  })
                }
                options={[
                  { label: 'Text', value: 'text' },
                  { label: 'File', value: 'file' },
                ]}
                data-testid={`wb-formdata-type-${row.id}`}
              />
              {row.fieldType === 'text' ? (
                <AutoComplete
                  size="small"
                  value={row.value}
                  options={suggestions}
                  onChange={(value) => updateRow(row.id, { value })}
                  onSelect={(value) => updateRow(row.id, { value })}
                  placeholder="字段值（支持 {{变量}}）"
                />
              ) : (
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
                  <label
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 4,
                      padding: '2px 8px',
                      border: '1px solid #d9d9d9',
                      borderRadius: 6,
                      fontSize: 12,
                      cursor: 'pointer',
                      flex: 'none',
                      background: '#fff',
                    }}
                  >
                    <UploadOutlined />
                    <span>选择文件</span>
                    <input
                      type="file"
                      style={{ display: 'none' }}
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (file) {
                          updateRow(row.id, {
                            file,
                            value: file.name,
                            savedFile: undefined,
                          });
                        }
                        e.target.value = '';
                      }}
                    />
                  </label>
                  {row.file ? (
                    <Tag
                      closable
                      color="blue"
                      onClose={() => updateRow(row.id, { file: undefined, value: '' })}
                      style={{ margin: 0, maxWidth: '100%', overflow: 'hidden', textOverflow: 'ellipsis' }}
                    >
                      {row.file.name} ({formatByteSize(row.file.size)})
                    </Tag>
                  ) : row.savedFile ? (
                    <Tag
                      closable
                      color="geekblue"
                      onClose={() => updateRow(row.id, { savedFile: undefined, value: '' })}
                      style={{ margin: 0, maxWidth: '100%', overflow: 'hidden', textOverflow: 'ellipsis' }}
                    >
                      已保存: {row.savedFile.filename}
                      {row.savedFile.size ? ` (${formatByteSize(row.savedFile.size)})` : ''}
                    </Tag>
                  ) : (
                    <span style={{ fontSize: 12, color: '#94a3b8' }}>未选择文件</span>
                  )}
                </div>
              )}
              <Button
                type="text"
                size="small"
                danger
                icon={<DeleteOutlined />}
                onClick={() => removeRow(row.id)}
                aria-label="删除字段"
              />
            </div>
          );
        })}
        {rows.length === 0 && (
          <div style={{ color: '#94a3b8', fontSize: 12, padding: '8px 0' }}>
            暂无 form-data 字段，点击上方按钮添加文本或文件字段。
          </div>
        )}
      </div>
    </div>
  );
}
