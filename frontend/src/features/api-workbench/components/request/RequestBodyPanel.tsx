import { Button, Segmented, Select, Space, Tag, message } from 'antd';
import { CompressOutlined, FormatPainterOutlined } from '@ant-design/icons';
import {
  CASE_BODY_MODE_OPTIONS,
  RAW_LANGUAGE_OPTIONS,
  type CaseBodyMode,
  type CaseRawLanguage,
} from '../../../../utils/caseRequestBody';
import type { RequestDraft, VariableMapEntry } from '../../store/types';
import { createKeyValueDraftRow } from '../../utils/draftMapper';
import CodeMirrorEditor from '../editor/CodeMirrorEditor';
import FormDataEditor from '../editor/FormDataEditor';
import KeyValueTable from '../editor/KeyValueTable';

export interface RequestBodyPanelProps {
  draft: RequestDraft;
  variableNames: string[];
  variableMap: Record<string, VariableMapEntry>;
  onChange: (patch: Partial<RequestDraft>) => void;
}

function tryFormatJson(raw: string, compact: boolean): string | null {
  try {
    const parsed = JSON.parse(raw);
    return JSON.stringify(parsed, null, compact ? 0 : 2);
  } catch {
    return null;
  }
}

export default function RequestBodyPanel({
  draft,
  variableNames,
  variableMap,
  onChange,
}: RequestBodyPanelProps) {
  function handleFormatRaw(compact: boolean) {
    const next = tryFormatJson(draft.body, compact);
    if (next === null) {
      message.warning('当前内容不是合法 JSON，无法格式化');
      return;
    }
    onChange({ body: next });
  }

  function handleUrlEncodedRowsChange(rows: ReturnType<typeof createKeyValueDraftRow>[]) {
    const obj: Record<string, string> = {};
    for (const r of rows) {
      if (!r.enabled) continue;
      const k = r.key.trim();
      if (k) obj[k] = r.value;
    }
    onChange({ formBody: JSON.stringify(obj, null, 2) });
  }

  const urlEncodedRows = (() => {
    try {
      const parsed = draft.formBody.trim() ? JSON.parse(draft.formBody) : {};
      if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') return [];
      return Object.entries(parsed).map(([k, v]) =>
        createKeyValueDraftRow(k, typeof v === 'string' ? v : JSON.stringify(v), true)
      );
    } catch {
      return [];
    }
  })();

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 8,
        }}
      >
        <Segmented
          size="small"
          value={draft.bodyMode}
          onChange={(v) => onChange({ bodyMode: v as CaseBodyMode })}
          options={CASE_BODY_MODE_OPTIONS}
          data-testid="wb-body-mode-segmented"
        />

        {draft.bodyMode === 'raw' && (
          <Space size={6}>
            <Select
              size="small"
              value={draft.rawLanguage}
              onChange={(rawLanguage: CaseRawLanguage) => onChange({ rawLanguage })}
              options={RAW_LANGUAGE_OPTIONS}
              style={{ width: 112 }}
            />
            {draft.rawLanguage === 'json' && (
              <>
                <Button
                  size="small"
                  icon={<FormatPainterOutlined />}
                  onClick={() => handleFormatRaw(false)}
                >
                  格式化
                </Button>
                <Button
                  size="small"
                  icon={<CompressOutlined />}
                  onClick={() => handleFormatRaw(true)}
                >
                  压缩
                </Button>
              </>
            )}
          </Space>
        )}
      </div>

      {draft.bodyMode === 'none' && (
        <div style={{ color: '#94a3b8', fontSize: 12, padding: '12px 0' }}>
          当前请求不携带请求体（GET / DELETE 等请求保持此项即可）。
        </div>
      )}

      {draft.bodyMode === 'raw' && (
        <CodeMirrorEditor
          value={draft.body}
          onChange={(body) => onChange({ body })}
          language={draft.rawLanguage === 'javascript' ? 'text' : draft.rawLanguage}
          variableMap={variableMap}
          minHeight="170px"
          maxHeight="380px"
          placeholder={
            draft.rawLanguage === 'json'
              ? '{\n  "name": "Ada"\n}'
              : '输入原始请求体内容...'
          }
          data-testid="wb-body-editor"
        />
      )}

      {draft.bodyMode === 'form-data' && (
        <FormDataEditor
          rows={draft.formFiles}
          onChange={(formFiles) => onChange({ formFiles })}
          variableNames={variableNames}
        />
      )}

      {draft.bodyMode === 'x-www-form-urlencoded' && (
        <KeyValueTable
          rows={urlEncodedRows}
          onChange={handleUrlEncodedRowsChange}
          keyPlaceholder="字段名"
          valuePlaceholder="字段值（支持 {{变量}}）"
          variableNames={variableNames}
          showDescription={false}
          bulkSeparator="="
          addButtonText="添加表单字段"
        />
      )}

      {draft.bodyMode === 'graphql' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div>
            <Space size={6} style={{ marginBottom: 4 }}>
              <span style={{ fontSize: 12, fontWeight: 600 }}>Query</span>
              <Tag color="purple" style={{ margin: 0, fontSize: 11 }}>
                GraphQL
              </Tag>
            </Space>
            <CodeMirrorEditor
              value={draft.graphqlQuery}
              onChange={(graphqlQuery) => onChange({ graphqlQuery })}
              language="graphql"
              variableMap={variableMap}
              minHeight="120px"
              maxHeight="260px"
              placeholder={'query User($id: ID!) {\n  user(id: $id) { id name }\n}'}
            />
          </div>
          <div>
            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
              Variables (JSON)
            </div>
            <CodeMirrorEditor
              value={draft.graphqlVariables}
              onChange={(graphqlVariables) => onChange({ graphqlVariables })}
              language="json"
              variableMap={variableMap}
              minHeight="90px"
              maxHeight="180px"
              placeholder='{"id": "1"}'
            />
          </div>
        </div>
      )}
    </div>
  );
}
