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
        defaultActiveKey={['pre-script']}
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
                    onClick={() =>
                      onChange({
                        preRequests: [
                          ...draft.preRequests,
                          {
                            id: nextDraftRowId('pre'),
                            enabled: true,
                            name: '前置请求',
                            method: 'GET',
                            url: '',
                            extract_rules: [],
                          },
                        ],
                      })
                    }
                  >
                    空白前置请求
                  </Button>
                </Space>

                {draft.preRequests.map((pre) => (
                  <div
                    key={pre.id}
                    style={{
                      display: 'grid',
                      gridTemplateColumns: '24px 120px 88px minmax(0, 1fr) 28px',
                      gap: 6,
                      alignItems: 'center',
                    }}
                  >
                    <Checkbox
                      checked={pre.enabled}
                      onChange={(e) =>
                        onChange({
                          preRequests: draft.preRequests.map((p) =>
                            p.id === pre.id ? { ...p, enabled: e.target.checked } : p
                          ),
                        })
                      }
                    />
                    <Input
                      size="small"
                      value={pre.name}
                      onChange={(e) =>
                        onChange({
                          preRequests: draft.preRequests.map((p) =>
                            p.id === pre.id ? { ...p, name: e.target.value } : p
                          ),
                        })
                      }
                      placeholder="名称"
                    />
                    <Select
                      size="small"
                      value={pre.method}
                      onChange={(method) =>
                        onChange({
                          preRequests: draft.preRequests.map((p) =>
                            p.id === pre.id ? { ...p, method } : p
                          ),
                        })
                      }
                      options={['GET', 'POST', 'PUT', 'DELETE'].map((m) => ({
                        value: m,
                        label: m,
                      }))}
                    />
                    <Input
                      size="small"
                      value={pre.url}
                      onChange={(e) =>
                        onChange({
                          preRequests: draft.preRequests.map((p) =>
                            p.id === pre.id ? { ...p, url: e.target.value } : p
                          ),
                        })
                      }
                      placeholder="前置请求 URL"
                    />
                    <Button
                      type="text"
                      size="small"
                      danger
                      icon={<DeleteOutlined />}
                      onClick={() =>
                        onChange({
                          preRequests: draft.preRequests.filter((p) => p.id !== pre.id),
                        })
                      }
                    />
                  </div>
                ))}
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
