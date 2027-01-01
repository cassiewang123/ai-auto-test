import { useEffect, useMemo, useState } from 'react';
import {
  Button,
  Empty,
  Form,
  Input,
  InputNumber,
  Select,
  Space,
  Table,
  Tag,
  Upload,
  message,
} from 'antd';
import {
  CheckCircleOutlined,
  DiffOutlined,
  FileProtectOutlined,
  PlusOutlined,
  ReloadOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { contractApi, projectApi } from '../services/api';
import type { Project } from '../types';
import JsonEditor from '../components/JsonEditor';
import { jsonFormValidator, parseJsonText } from '../utils/json';
import '../features/auto-test/styles/auto-test-studio.css';

const { TextArea } = Input;

const DEFAULT_SPEC = `{
  "openapi": "3.0.0",
  "info": { "title": "示例契约", "version": "1.0.0" },
  "paths": {
    "/orders/{order_id}": {
      "get": {
        "parameters": [
          { "name": "order_id", "in": "path", "required": true, "schema": { "type": "integer" } }
        ],
        "responses": {
          "200": {
            "description": "ok",
            "content": {
              "application/json": {
                "schema": {
                  "type": "object",
                  "required": ["id", "status"],
                  "properties": {
                    "id": { "type": "integer" },
                    "status": { "type": "string" }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}`;

interface ContractVersion {
  id: string;
  contract_id: string;
  name: string;
  version: number;
  status: string;
  project_id?: string | null;
  openapi_spec?: Record<string, unknown> | null;
  created_at?: string | null;
}

interface ContractDiff {
  id: string;
  from_version: number;
  to_version: number;
  breaking_changes: Array<Record<string, any>>;
  non_breaking_changes: Array<Record<string, any>>;
  created_at?: string | null;
}

interface ValidateResult {
  contract_id: string;
  version: number;
  passed: boolean;
  issues: Array<Record<string, any>>;
}

function formatSpec(spec: unknown): string {
  if (!spec) return '';
  if (typeof spec === 'string') return spec;
  try {
    return JSON.stringify(spec, null, 2);
  } catch {
    return '';
  }
}

function changeSummary(change: Record<string, any>): string {
  const parts: string[] = [];
  if (change.type) parts.push(String(change.type));
  if (change.location) parts.push(String(change.location));
  else if (change.name) parts.push(String(change.name));
  else if (change.path) parts.push(String(change.path));
  else if (change.field) parts.push(String(change.field));
  const fromTo =
    change.from !== undefined || change.to !== undefined
      ? ` (${String(change.from ?? '-')} → ${String(change.to ?? '-')})`
      : '';
  return `${parts.join(' · ')}${fromTo}`;
}

export default function ContractsPage() {
  const [contracts, setContracts] = useState<ContractVersion[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [projects, setProjects] = useState<Project[]>([]);
  const [saving, setSaving] = useState(false);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [versions, setVersions] = useState<ContractVersion[]>([]);
  const [diffFrom, setDiffFrom] = useState<number | undefined>();
  const [diffTo, setDiffTo] = useState<number | undefined>();
  const [diffs, setDiffs] = useState<ContractDiff[]>([]);
  const [diffLoading, setDiffLoading] = useState(false);

  const [newVersionSpec, setNewVersionSpec] = useState(DEFAULT_SPEC);
  const [addingVersion, setAddingVersion] = useState(false);

  const [validateForm] = Form.useForm();
  const [validating, setValidating] = useState(false);
  const [validateResult, setValidateResult] = useState<ValidateResult | null>(null);

  const createForm = Form.useForm()[0];

  async function loadContracts() {
    setLoading(true);
    try {
      const res = await contractApi.list({ page: 1, page_size: 100 });
      const list = res.data || [];
      setContracts(list);
      setTotal(res.total ?? list.length);
      if (!selectedId && list.length > 0) {
        void selectContract(list[0].contract_id);
      }
    } catch (e: any) {
      message.error(e.message || '加载契约失败');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadContracts();
    projectApi
      .listAll()
      .then((res) => setProjects(res.data || []))
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const selectedContract = useMemo(
    () => contracts.find((item) => item.contract_id === selectedId) || null,
    [contracts, selectedId]
  );

  async function selectContract(contractId: string) {
    setSelectedId(contractId);
    setValidateResult(null);
    setDiffs([]);
    setDiffFrom(undefined);
    setDiffTo(undefined);
    validateForm.resetFields();
    try {
      const res = await contractApi.versions(contractId);
      setVersions(res.data || []);
    } catch (e: any) {
      message.error(e.message || '加载版本失败');
    }
  }

  async function handleCreate() {
    try {
      const values = await createForm.validateFields();
      const spec = parseJsonText(values.openapi_spec, 'OpenAPI 规范', {
        expectedType: 'object',
        allowEmpty: false,
      }) as Record<string, unknown>;
      setSaving(true);
      const res = await contractApi.create({
        name: values.name,
        openapi_spec: spec,
        project_id: values.project_id || null,
      });
      message.success('契约创建成功');
      createForm.resetFields();
      createForm.setFieldsValue({ openapi_spec: DEFAULT_SPEC });
      await loadContracts();
      if (res.data?.contract_id) {
        await selectContract(res.data.contract_id);
      }
    } catch (e: any) {
      if (e?.errorFields) return;
      message.error(e.message || '创建失败');
    } finally {
      setSaving(false);
    }
  }

  async function handleAddVersion() {
    if (!selectedId) return;
    try {
      const spec = parseJsonText(newVersionSpec, 'OpenAPI 规范', {
        expectedType: 'object',
        allowEmpty: false,
      }) as Record<string, unknown>;
      setAddingVersion(true);
      await contractApi.addVersion(selectedId, { openapi_spec: spec });
      message.success('已创建新版本并计算差异');
      await loadContracts();
      const res = await contractApi.versions(selectedId);
      const list = res.data || [];
      setVersions(list);
      if (list.length >= 2) {
        const latest = list[list.length - 1];
        const prev = list[list.length - 2];
        setDiffFrom(prev.version);
        setDiffTo(latest.version);
        await fetchDiff(selectedId, prev.version, latest.version);
      }
    } catch (e: any) {
      if (e?.errorFields) return;
      message.error(e.message || '新增版本失败');
    } finally {
      setAddingVersion(false);
    }
  }

  async function fetchDiff(
    contractId = selectedId || '',
    from = diffFrom,
    to = diffTo
  ) {
    if (!contractId) return;
    setDiffLoading(true);
    try {
      const res = await contractApi.diff(contractId, {
        from_version: from,
        to_version: to,
      });
      setDiffs(res.data || []);
    } catch (e: any) {
      message.error(e.message || '获取差异失败');
    } finally {
      setDiffLoading(false);
    }
  }

  async function handleValidate() {
    if (!selectedId) {
      message.warning('请先选择契约');
      return;
    }
    try {
      const values = await validateForm.validateFields();
      let requestBody: unknown = undefined;
      if (values.request_body && String(values.request_body).trim()) {
        requestBody = parseJsonText(values.request_body, '请求体');
      }
      let responseBody: unknown = undefined;
      if (values.response_body && String(values.response_body).trim()) {
        responseBody = parseJsonText(values.response_body, '响应体');
      }
      setValidating(true);
      const res = await contractApi.validate(selectedId, {
        method: values.method,
        path: values.path,
        status_code: values.status_code ?? null,
        request_body: requestBody ?? null,
        response_body: responseBody ?? null,
      });
      setValidateResult(res.data);
      message.success(res.data?.passed ? '校验通过' : '校验未通过');
    } catch (e: any) {
      if (e?.errorFields) return;
      message.error(e.message || '校验失败');
    } finally {
      setValidating(false);
    }
  }

  function handleUploadSpec(file: File, onSet: (text: string) => void) {
    const reader = new FileReader();
    reader.onload = () => {
      onSet(String(reader.result || ''));
      message.success(`已读取文件 ${file.name}`);
    };
    reader.onerror = () => message.error('文件读取失败');
    reader.readAsText(file);
    return false;
  }

  const versionOptions = versions.map((v) => ({
    label: `v${v.version}（${v.status}）`,
    value: v.version,
  }));

  return (
    <div className="at-shell">
      <header className="at-header">
        <div className="at-header-main">
          <h1 className="at-title">契约测试</h1>
          <p className="at-subtitle">
            管理 OpenAPI 契约版本、对比破坏性变更，并用实际请求/响应在线校验契约
          </p>
        </div>
        <div className="at-header-actions">
          <Button icon={<ReloadOutlined />} onClick={() => loadContracts()}>
            刷新
          </Button>
        </div>
      </header>

      <div className="at-grid">
        <section className="at-card at-config-card">
          <div className="at-card-header">
            <h2 className="at-card-title">
              <PlusOutlined /> 新建契约
            </h2>
          </div>
          <Form
            form={createForm}
            layout="vertical"
            className="at-config-form"
            initialValues={{ openapi_spec: DEFAULT_SPEC }}
          >
            <div className="at-section">
              <Form.Item
                name="name"
                label="契约名称"
                rules={[{ required: true, message: '请输入契约名称' }]}
              >
                <Input placeholder="如：订单服务契约" data-testid="contract-name-input" />
              </Form.Item>
              <Form.Item name="project_id" label="所属项目">
                <Select
                  allowClear
                  placeholder="选择项目（可选）"
                  options={projects.map((p) => ({ label: p.name, value: p.id }))}
                />
              </Form.Item>
              <Form.Item
                label="OpenAPI JSON（粘贴或上传）"
                extra="支持 OpenAPI 3 / Swagger 2 JSON 文档"
              >
                <Upload
                  accept=".json,application/json"
                  showUploadList={false}
                  beforeUpload={(file) =>
                    handleUploadSpec(file as unknown as File, (text) =>
                      createForm.setFieldValue('openapi_spec', text)
                    )
                  }
                >
                  <Button size="small" icon={<UploadOutlined />}>
                    上传 JSON 文件
                  </Button>
                </Upload>
              </Form.Item>
              <Form.Item
                name="openapi_spec"
                label="OpenAPI 规范"
                rules={[
                  {
                    validator: jsonFormValidator('OpenAPI 规范', {
                      expectedType: 'object',
                      allowEmpty: false,
                    }),
                  },
                ]}
              >
                <JsonEditor
                  rows={10}
                  expectedType="object"
                  allowEmpty={false}
                  placeholder="粘贴 OpenAPI JSON"
                  data-testid="contract-spec-input"
                />
              </Form.Item>
              <Button
                type="primary"
                className="at-btn-primary"
                loading={saving}
                onClick={handleCreate}
                data-testid="contract-create-btn"
                icon={<PlusOutlined />}
              >
                创建契约
              </Button>
            </div>
          </Form>
        </section>

        <div className="at-workspace-col">
          <section className="at-card">
            <div className="at-card-header">
              <h2 className="at-card-title">
                <FileProtectOutlined /> 契约列表
              </h2>
              <div className="at-card-meta">
                <span>共 {total} 个契约</span>
              </div>
            </div>
            <Table
              rowKey="id"
              size="middle"
              loading={loading}
              dataSource={contracts}
              pagination={false}
              locale={{ emptyText: <Empty description="暂无契约" /> }}
              rowClassName={(record) =>
                record.contract_id === selectedId ? 'ant-table-row-selected' : ''
              }
              onRow={(record) => ({
                onClick: () => void selectContract(record.contract_id),
                style: { cursor: 'pointer' },
              })}
              columns={[
                { title: '名称', dataIndex: 'name', ellipsis: true },
                {
                  title: '版本',
                  dataIndex: 'version',
                  width: 80,
                  render: (v: number) => `v${v}`,
                },
                {
                  title: '状态',
                  dataIndex: 'status',
                  width: 100,
                  render: (s: string) => (
                    <Tag color={s === 'active' ? 'green' : 'default'}>{s}</Tag>
                  ),
                },
                {
                  title: '创建时间',
                  dataIndex: 'created_at',
                  width: 170,
                  render: (t?: string | null) =>
                    t ? new Date(t).toLocaleString('zh-CN') : '-',
                },
              ]}
            />
          </section>

          {selectedContract && (
            <>
              <section className="at-card">
                <div className="at-card-header">
                  <h2 className="at-card-title">
                    <DiffOutlined /> {selectedContract.name} · 版本与差异
                  </h2>
                  <div className="at-card-meta">
                    <span>contract_id: {selectedContract.contract_id.slice(0, 8)}…</span>
                  </div>
                </div>
                <div className="at-section">
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                    {versions.map((v) => (
                      <Tag
                        key={v.id}
                        color={v.status === 'active' ? 'green' : 'default'}
                        style={{ cursor: 'pointer' }}
                        onClick={() => {
                          setNewVersionSpec(formatSpec(v.openapi_spec));
                          message.info(`已载入 v${v.version} 规范到右侧编辑器`);
                        }}
                      >
                        v{v.version} · {v.status}
                      </Tag>
                    ))}
                  </div>

                  <div style={{ marginTop: 12 }}>
                    <div style={{ fontWeight: 600, marginBottom: 6 }}>
                      新增版本（粘贴完整 OpenAPI 规范，自动计算与上一版本的差异）
                    </div>
                    <TextArea
                      rows={8}
                      value={newVersionSpec}
                      onChange={(e) => setNewVersionSpec(e.target.value)}
                      data-testid="contract-new-version-input"
                      style={{ fontFamily: 'Consolas, "Courier New", monospace' }}
                    />
                    <Space style={{ marginTop: 8 }}>
                      <Button
                        type="primary"
                        className="at-btn-primary"
                        icon={<PlusOutlined />}
                        loading={addingVersion}
                        onClick={handleAddVersion}
                        data-testid="contract-add-version-btn"
                      >
                        新增版本
                      </Button>
                      <Button
                        icon={<UploadOutlined />}
                        onClick={() => {
                          const input = document.createElement('input');
                          input.type = 'file';
                          input.accept = '.json,application/json';
                          input.onchange = () => {
                            const file = input.files?.[0];
                            if (file) {
                              handleUploadSpec(file, setNewVersionSpec);
                            }
                          };
                          input.click();
                        }}
                      >
                        从文件载入
                      </Button>
                    </Space>
                  </div>

                  <div style={{ marginTop: 16 }}>
                    <Space wrap>
                      <Select
                        allowClear
                        placeholder="起始版本"
                        style={{ width: 150 }}
                        options={versionOptions}
                        value={diffFrom}
                        onChange={(v) => setDiffFrom(v)}
                      />
                      <Select
                        allowClear
                        placeholder="目标版本"
                        style={{ width: 150 }}
                        options={versionOptions}
                        value={diffTo}
                        onChange={(v) => setDiffTo(v)}
                      />
                      <Button
                        icon={<DiffOutlined />}
                        loading={diffLoading}
                        onClick={() => void fetchDiff()}
                        data-testid="contract-diff-btn"
                      >
                        对比差异
                      </Button>
                    </Space>
                  </div>

                  {diffs.length > 0 && (
                    <div style={{ marginTop: 12 }}>
                      {diffs.map((diff) => (
                        <div
                          key={diff.id || `${diff.from_version}-${diff.to_version}`}
                          style={{ marginBottom: 12 }}
                          data-testid="contract-diff-result"
                        >
                          <div style={{ fontWeight: 600, marginBottom: 6 }}>
                            v{diff.from_version} → v{diff.to_version}
                          </div>
                          <div
                            style={{
                              display: 'grid',
                              gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
                              gap: 10,
                            }}
                          >
                            <div
                              style={{
                                border: '1px solid #fecdd3',
                                background: '#fff1f2',
                                borderRadius: 8,
                                padding: 10,
                              }}
                            >
                              <div style={{ color: '#be123c', fontWeight: 600 }}>
                                破坏性变更（{diff.breaking_changes?.length || 0}）
                              </div>
                              {diff.breaking_changes?.length ? (
                                <ul style={{ margin: '6px 0 0', paddingLeft: 18 }}>
                                  {diff.breaking_changes.map((c, idx) => (
                                    <li key={idx} style={{ fontSize: 12 }}>
                                      {changeSummary(c)}
                                    </li>
                                  ))}
                                </ul>
                              ) : (
                                <div style={{ fontSize: 12, color: '#64748b' }}>
                                  无
                                </div>
                              )}
                            </div>
                            <div
                              style={{
                                border: '1px solid #b7dfd8',
                                background: '#e6f4f1',
                                borderRadius: 8,
                                padding: 10,
                              }}
                            >
                              <div style={{ color: '#0f766e', fontWeight: 600 }}>
                                非破坏性变更（{diff.non_breaking_changes?.length || 0}）
                              </div>
                              {diff.non_breaking_changes?.length ? (
                                <ul style={{ margin: '6px 0 0', paddingLeft: 18 }}>
                                  {diff.non_breaking_changes.map((c, idx) => (
                                    <li key={idx} style={{ fontSize: 12 }}>
                                      {changeSummary(c)}
                                    </li>
                                  ))}
                                </ul>
                              ) : (
                                <div style={{ fontSize: 12, color: '#64748b' }}>
                                  无
                                </div>
                              )}
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </section>

              <section className="at-card">
                <div className="at-card-header">
                  <h2 className="at-card-title">
                    <CheckCircleOutlined /> 在线校验
                  </h2>
                  <div className="at-card-meta">
                    <span>按最新 active 版本校验实际请求/响应</span>
                  </div>
                </div>
                <Form
                  form={validateForm}
                  layout="vertical"
                  className="at-config-form"
                  initialValues={{
                    method: 'GET',
                    path: '/orders/1',
                    status_code: 200,
                    request_body: '',
                    response_body: '{"id": 1, "status": "PAID"}',
                  }}
                >
                  <div className="at-section">
                    <div className="at-field-row">
                      <Form.Item
                        name="method"
                        label="HTTP 方法"
                        rules={[{ required: true, message: '请选择方法' }]}
                      >
                        <Select
                          options={['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].map(
                            (m) => ({ label: m, value: m })
                          )}
                          data-testid="contract-validate-method"
                        />
                      </Form.Item>
                      <Form.Item
                        name="status_code"
                        label="状态码"
                        rules={[{ required: true, message: '请输入状态码' }]}
                      >
                        <InputNumber min={100} max={599} style={{ width: '100%' }} />
                      </Form.Item>
                    </div>
                    <Form.Item
                      name="path"
                      label="请求路径"
                      rules={[{ required: true, message: '请输入路径' }]}
                    >
                      <Input placeholder="/orders/1" data-testid="contract-validate-path" />
                    </Form.Item>
                    <Form.Item name="request_body" label="请求体（JSON，可选）">
                      <TextArea rows={2} placeholder='{"qty": 1}' />
                    </Form.Item>
                    <Form.Item name="response_body" label="响应体（JSON）">
                      <TextArea rows={3} data-testid="contract-validate-response" />
                    </Form.Item>
                    <Button
                      type="primary"
                      className="at-btn-primary"
                      icon={<CheckCircleOutlined />}
                      loading={validating}
                      onClick={handleValidate}
                      data-testid="contract-validate-btn"
                    >
                      校验
                    </Button>

                    {validateResult && (
                      <div
                        data-testid="contract-validate-result"
                        style={{
                          marginTop: 12,
                          padding: 12,
                          borderRadius: 8,
                          border: `1px solid ${validateResult.passed ? '#b7dfd8' : '#fecdd3'}`,
                          background: validateResult.passed ? '#e6f4f1' : '#fff1f2',
                        }}
                      >
                        <div
                          style={{
                            fontWeight: 600,
                            color: validateResult.passed ? '#0f766e' : '#be123c',
                          }}
                        >
                          {validateResult.passed ? '校验通过' : '校验未通过'}（v
                          {validateResult.version}）
                        </div>
                        {validateResult.issues?.length > 0 && (
                          <ul style={{ margin: '8px 0 0', paddingLeft: 18 }}>
                            {validateResult.issues.map((issue, idx) => (
                              <li key={idx} style={{ fontSize: 12 }}>
                                {issue.type}: {issue.message}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )}
                  </div>
                </Form>
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
