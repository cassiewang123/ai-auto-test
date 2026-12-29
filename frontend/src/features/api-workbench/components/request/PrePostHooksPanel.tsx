import { Button, Checkbox, Collapse, Input, Select, Space, Tag } from 'antd';
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import type { TestCase } from '../../../../types';
import type {
  ExtractRuleDraftRow,
  PreRequestDraft,
  RequestDraft,
  VariableMapEntry,
} from '../../store/types';
import {
  createExtractRuleDraftRow,
  nextDraftRowId,
} from '../../utils/draftMapper';
import CodeMirrorEditor from '../editor/CodeMirrorEditor';

export interface PrePostHooksPanelProps {
  mode: 'hooks' | 'extract';
  draft: RequestDraft;
  availableCases: TestCase[];
  variableMap: Record<string, VariableMapEntry>;
  onChange: (patch: Partial<RequestDraft>) => void;
}

const EXTRACT_SOURCE_OPTIONS = [
  { label: 'JSONPath', value: 'json_path' },
  { label: 'Regex', value: 'regex' },
  { label: 'Header', value: 'header' },
];

function safeJsonStringify(value: unknown, fallback = '{}'): string {
  if (value === undefined || value === null) return fallback;
  if (typeof value === 'string') return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return fallback;
  }
}

function tryParseJson(raw: string): { ok: true; value: any } | { ok: false } {
  const trimmed = raw.trim();
  if (!trimmed) return { ok: true, value: undefined };
  try {
    return { ok: true, value: JSON.parse(trimmed) };
  } catch {
    return { ok: false };
  }
}

export default function PrePostHooksPanel({
  mode,
  draft,
  availableCases,
  variableMap,
  onChange,
}: PrePostHooksPanelProps) {
  if (mode === 'extract') {
    const updateRule = (id: string, patch: Partial<ExtractRuleDraftRow>) => {
      onChange({
        extractRules: draft.extractRules.map((r) =>
          r.id === id ? { ...r, ...patch } : r
        ),
      });
    };

    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        <Space>
          <Button
            size="small"
            icon={<PlusOutlined />}
            onClick={() =>
              onChange({
                extractRules: [...draft.extractRules, createExtractRuleDraftRow()],
              })
            }
          >
            添加提取规则
          </Button>
          <span style={{ fontSize: 12, color: '#64748b' }}>
            也可以在响应 JSON 树中悬浮字段点击「+ 提取」自动生成
          </span>
        </Space>

        {draft.extractRules.map((rule) => (
          <div
            key={rule.id}
            style={{
              display: 'grid',
              gridTemplateColumns: 'minmax(110px, 0.9fr) 110px minmax(0, 1.5fr) 28px',
              gap: 6,
              alignItems: 'center',
            }}
          >
            <Input
              size="small"
              value={rule.name}
              onChange={(e) => updateRule(rule.id, { name: e.target.value })}
              placeholder="变量名 (如 token)"
            />
            <Select
              size="small"
              value={rule.source}
              onChange={(source) => updateRule(rule.id, { source })}
              options={EXTRACT_SOURCE_OPTIONS}
            />
            <Input
              size="small"
              value={rule.expression}
              onChange={(e) => updateRule(rule.id, { expression: e.target.value })}
              placeholder="$.data.token"
            />
            <Button
              type="text"
              size="small"
              danger
              icon={<DeleteOutlined />}
              onClick={() =>
                onChange({
                  extractRules: draft.extractRules.filter((r) => r.id !== rule.id),
                })
              }
            />
          </div>
        ))}

        {draft.extractRules.length === 0 && (
          <div style={{ color: '#94a3b8', fontSize: 12, padding: '8px 0' }}>
            暂无变量提取规则。
          </div>
        )}
      </div>
    );
  }

  const updatePre = (id: string, patch: Partial<PreRequestDraft>) => {
    onChange({
      preRequests: draft.preRequests.map((p) => (p.id === id ? { ...p, ...patch } : p)),
    });
  };

  const addPreFromCase = (caseId: string) => {
    const tc = availableCases.find((c) => c.id === caseId);
    if (!tc) return;
    const item: PreRequestDraft = {
      id: nextDraftRowId('pre'),
      enabled: true,
      name: tc.title,
      method: tc.method,
      url: tc.url,
      headers: tc.headers ?? {},
      params: tc.params ?? {},
      body: tc.body,
      extract_rules: tc.extract_rules ?? [],
    };
    onChange({ preRequests: [...draft.preRequests, item] });
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <Collapse
        size="small"
        defaultActiveKey={['pre-requests', 'pre-script']}
        items={[
          {
            key: 'pre-requests',
            label: `前置请求链 (${draft.preRequests.length})`,
            children: (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                <Space wrap>
                  <Select
                    size="small"
                    showSearch
                    optionFilterProp="label"
                    placeholder="从当前项目接口快速添加前置请求..."
                    style={{ width: 280 }}
                    value={undefined}
                    onSelect={(val) => {
                      if (val) addPreFromCase(val);
                    }}
                    options={availableCases.map((tc) => ({
                      value: tc.id,
                      label: `[${tc.method}] ${tc.title}`,
                    }))}
                  />
                  <Button
                    size="small"
                    icon={<PlusOutlined />}
                    data-testid="wb-add-pre-request"
                    onClick={() =>
                      onChange({
                        preRequests: [
                          ...draft.preRequests,
                          {
                            id: nextDraftRowId('pre'),
                            enabled: true,
                            name: `前置请求 ${draft.preRequests.length + 1}`,
                            method: 'POST',
                            url: '',
                            headers: {},
                            params: {},
                            body: undefined,
                            extract_rules: [],
                          },
                        ],
                      })
                    }
                  >
                    空白前置请求
                  </Button>
                </Space>

                {draft.preRequests.length > 0 && (
                  <Collapse
                    size="small"
                    items={draft.preRequests.map((pre) => {
                      const rules = Array.isArray(pre.extract_rules)
                        ? pre.extract_rules
                        : [];
                      return {
                        key: pre.id,
                        label: (
                          <Space size={8} onClick={(e) => e.stopPropagation()}>
                            <Checkbox
                              checked={pre.enabled}
                              onChange={(e) =>
                                updatePre(pre.id, { enabled: e.target.checked })
                              }
                            />
                            <Tag color="blue" style={{ margin: 0, fontSize: 10 }}>
                              {pre.method}
                            </Tag>
                            <span style={{ fontWeight: 500, fontSize: 12 }}>
                              {pre.name || '未命名'}
                            </span>
                            <code style={{ fontSize: 11, color: '#64748b' }}>
                              {pre.url || '(未填 URL)'}
                            </code>
                            {rules.length > 0 && (
                              <Tag color="purple" style={{ margin: 0, fontSize: 10 }}>
                                提取 {rules.length}
                              </Tag>
                            )}
                          </Space>
                        ),
                        extra: (
                          <Button
                            type="text"
                            size="small"
                            danger
                            icon={<DeleteOutlined />}
                            onClick={(e) => {
                              e.stopPropagation();
                              onChange({
                                preRequests: draft.preRequests.filter(
                                  (p) => p.id !== pre.id
                                ),
                              });
                            }}
                          />
                        ),
                        children: (
                          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                            <div
                              style={{
                                display: 'grid',
                                gridTemplateColumns: '150px 92px minmax(0, 1fr)',
                                gap: 6,
                              }}
                            >
                              <Input
                                size="small"
                                value={pre.name}
                                onChange={(e) => updatePre(pre.id, { name: e.target.value })}
                                placeholder="名称"
                              />
                              <Select
                                size="small"
                                value={pre.method}
                                onChange={(method) => updatePre(pre.id, { method })}
                                options={['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].map((m) => ({
                                  value: m,
                                  label: m,
                                }))}
                              />
                              <Input
                                size="small"
                                value={pre.url}
                                onChange={(e) => updatePre(pre.id, { url: e.target.value })}
                                placeholder="前置请求 URL"
                              />
                            </div>

                            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                              <div>
                                <div style={{ fontSize: 11.5, fontWeight: 600, marginBottom: 4 }}>
                                  Headers (JSON)
                                </div>
                                <CodeMirrorEditor
                                  value={safeJsonStringify(pre.headers, '{}')}
                                  onChange={(val) => {
                                    const parsed = tryParseJson(val);
                                    if (parsed.ok && parsed.value && typeof parsed.value === 'object') {
                                      updatePre(pre.id, { headers: parsed.value });
                                    }
                                  }}
                                  language="json"
                                  variableMap={variableMap}
                                  minHeight="76px"
                                  maxHeight="140px"
                                />
                              </div>
                              <div>
                                <div style={{ fontSize: 11.5, fontWeight: 600, marginBottom: 4 }}>
                                  Params (JSON)
                                </div>
                                <CodeMirrorEditor
                                  value={safeJsonStringify(pre.params, '{}')}
                                  onChange={(val) => {
                                    const parsed = tryParseJson(val);
                                    if (parsed.ok && parsed.value && typeof parsed.value === 'object') {
                                      updatePre(pre.id, { params: parsed.value });
                                    }
                                  }}
                                  language="json"
                                  variableMap={variableMap}
                                  minHeight="76px"
                                  maxHeight="140px"
                                />
                              </div>
                            </div>

                            <div>
                              <div style={{ fontSize: 11.5, fontWeight: 600, marginBottom: 4 }}>
                                Body (JSON)
                              </div>
                              <CodeMirrorEditor
                                value={safeJsonStringify(pre.body, '')}
                                onChange={(val) => {
                                  const parsed = tryParseJson(val);
                                  updatePre(pre.id, { body: parsed.ok ? parsed.value : val });
                                }}
                                language="json"
                                variableMap={variableMap}
                                minHeight="76px"
                                maxHeight="160px"
                                placeholder='{"username": "admin"}'
                                data-testid={`wb-pre-body-${pre.id}`}
                              />
                            </div>

                            <div>
                              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                                <span style={{ fontSize: 11.5, fontWeight: 600 }}>
                                  提取变量 ({rules.length})
                                </span>
                                <Button
                                  size="small"
                                  type="dashed"
                                  icon={<PlusOutlined />}
                                  onClick={() =>
                                    updatePre(pre.id, {
                                      extract_rules: [
                                        ...rules,
                                        { name: '', source: 'json_path', expression: '$.data.token' },
                                      ],
                                    })
                                  }
                                >
                                  添加提取规则
                                </Button>
                              </div>
                              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                                {rules.map((rule: any, rIdx: number) => (
                                  <div
                                    key={rIdx}
                                    style={{
                                      display: 'grid',
                                      gridTemplateColumns: '120px 104px minmax(0, 1fr) 28px',
                                      gap: 6,
                                      alignItems: 'center',
                                    }}
                                  >
                                    <Input
                                      size="small"
                                      value={rule.name || ''}
                                      placeholder="变量名"
                                      onChange={(e) => {
                                        const next = [...rules];
                                        next[rIdx] = { ...rule, name: e.target.value };
                                        updatePre(pre.id, { extract_rules: next });
                                      }}
                                    />
                                    <Select
                                      size="small"
                                      value={rule.source || 'json_path'}
                                      options={EXTRACT_SOURCE_OPTIONS}
                                      onChange={(source) => {
                                        const next = [...rules];
                                        next[rIdx] = { ...rule, source };
                                        updatePre(pre.id, { extract_rules: next });
                                      }}
                                    />
                                    <Input
                                      size="small"
                                      value={rule.expression || ''}
                                      placeholder="$.data.token"
                                      onChange={(e) => {
                                        const next = [...rules];
                                        next[rIdx] = { ...rule, expression: e.target.value };
                                        updatePre(pre.id, { extract_rules: next });
                                      }}
                                    />
                                    <Button
                                      type="text"
                                      size="small"
                                      danger
                                      icon={<DeleteOutlined />}
                                      onClick={() => {
                                        updatePre(pre.id, {
                                          extract_rules: rules.filter((_: any, i: number) => i !== rIdx),
                                        });
                                      }}
                                    />
                                  </div>
                                ))}
                              </div>
                            </div>
                          </div>
                        ),
                      };
                    })}
                  />
                )}
              </div>
            ),
          },
          {
            key: 'pre-script',
            label: (
              <Space size={6}>
                <span>前置脚本 (Python)</span>
                {draft.preScript.trim() && (
                  <Tag color="blue" style={{ margin: 0, fontSize: 10 }}>
                    已配置
                  </Tag>
                )}
              </Space>
            ),
            children: (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <Space size={6} wrap>
                  <Button
                    size="small"
                    onClick={() =>
                      onChange({
                        preScript: `${draft.preScript ? `${draft.preScript}\n` : ''}variables["ts"] = "demo"\n`,
                      })
                    }
                  >
                    + 写入变量
                  </Button>
                </Space>
                <CodeMirrorEditor
                  value={draft.preScript}
                  onChange={(preScript) => onChange({ preScript })}
                  language="python"
                  variableMap={variableMap}
                  minHeight="110px"
                  maxHeight="220px"
                  placeholder='# 可读写 variables 字典\n# variables["key"] = "value"'
                />
              </div>
            ),
          },
          {
            key: 'post-script',
            label: (
              <Space size={6}>
                <span>后置脚本 (Python)</span>
                {draft.postScript.trim() && (
                  <Tag color="purple" style={{ margin: 0, fontSize: 10 }}>
                    已配置
                  </Tag>
                )}
              </Space>
            ),
            children: (
              <CodeMirrorEditor
                value={draft.postScript}
                onChange={(postScript) => onChange({ postScript })}
                language="python"
                variableMap={variableMap}
                minHeight="110px"
                maxHeight="220px"
                placeholder="# 可访问 response 与 variables\n# print(response.get('status_code'))"
              />
            ),
          },
        ]}
      />
    </div>
  );
}
