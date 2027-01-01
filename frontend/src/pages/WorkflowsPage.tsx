import { useEffect, useState } from 'react';
import {
  Button,
  Empty,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  message,
} from 'antd';
import {
  BranchesOutlined,
  CaretRightOutlined,
  DeleteOutlined,
  EditOutlined,
  PlusOutlined,
  ReloadOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { workflowApi, projectApi } from '../services/api';
import type { Project } from '../types';
import JsonEditor from '../components/JsonEditor';
import { jsonFormValidator } from '../utils/json';
import '../features/auto-test/styles/auto-test-studio.css';

const DEFAULT_NODES = `[
  {
    "id": "n1",
    "type": "http_request",
    "config": {
      "method": "GET",
      "url": "http://127.0.0.1:18081/status/200",
      "timeout": 10
    }
  },
  {
    "id": "n2",
    "type": "delay",
    "config": { "seconds": 0.2 }
  }
]`;

const DEFAULT_EDGES = `[
  { "source": "n1", "target": "n2" }
]`;

const NODE_TEMPLATES: Array<{ label: string; value: string; json: string }> = [
  {
    label: 'test_case 测试用例',
    value: 'test_case',
    json: JSON.stringify(
      { id: 'n_case', type: 'test_case', config: { test_case_id: '', environment_id: '' } },
      null,
      2
    ),
  },
  {
    label: 'http_request HTTP 请求',
    value: 'http_request',
    json: JSON.stringify(
      {
        id: 'n_http',
        type: 'http_request',
        config: { method: 'GET', url: 'http://127.0.0.1:18081/status/200', timeout: 10 },
      },
      null,
      2
    ),
  },
  {
    label: 'delay 等待',
    value: 'delay',
    json: JSON.stringify({ id: 'n_delay', type: 'delay', config: { seconds: 0.2 } }, null, 2),
  },
  {
    label: 'condition 条件判断',
    value: 'condition',
    json: JSON.stringify(
      { id: 'n_cond', type: 'condition', config: { variable: 'flag', operator: 'eq', value: 'ok' } },
      null,
      2
    ),
  },
  {
    label: 'set_variable 设置变量',
    value: 'set_variable',
    json: JSON.stringify(
      { id: 'n_set', type: 'set_variable', config: { name: 'flag', value: 'ok' } },
      null,
      2
    ),
  },
];

interface WorkflowDefinition {
  id: string;
  name: string;
  description?: string | null;
  project_id?: string | null;
  nodes?: Array<Record<string, any>> | null;
  edges?: Array<Record<string, any>> | null;
  version: number;
  status: string;
  updated_at?: string | null;
}

interface WorkflowRun {
  id: string;
  workflow_id: string;
  workflow_version?: number | null;
  status: string;
  node_results?: Array<Record<string, any>> | null;
  error_message?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  duration_ms?: number;
}

function formatJson(value: unknown, fallback: string): string {
  if (value === null || value === undefined) return fallback;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return fallback;
  }
}

function runDurationMs(run: WorkflowRun): number | null {
  if (!run.started_at || !run.finished_at) return null;
  const diff = new Date(run.finished_at).getTime() - new Date(run.started_at).getTime();
  return Number.isFinite(diff) && diff >= 0 ? diff : null;
}

function nodeStatusColor(status?: string): string {
  if (status === 'succeeded') return 'green';
  if (status === 'failed') return 'red';
  if (status === 'skipped') return 'orange';
  return 'default';
}

export default function WorkflowsPage() {
  const [workflows, setWorkflows] = useState<WorkflowDefinition[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [projects, setProjects] = useState<Project[]>([]);
  const [saving, setSaving] = useState(false);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<WorkflowDefinition | null>(null);
  const [form] = Form.useForm();

  const [runContext, setRunContext] = useState('');
  const [runningId, setRunningId] = useState<string | null>(null);
  const [runResult, setRunResult] = useState<{ workflow: WorkflowDefinition; run: WorkflowRun } | null>(
    null
  );

  async function loadWorkflows() {
    setLoading(true);
    try {
      const res = await workflowApi.list({ page: 1, page_size: 100 });
      const list = res.data || [];
      setWorkflows(list);
      setTotal(res.total ?? list.length);
    } catch (e: any) {
      message.error(e.message || '加载工作流失败');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadWorkflows();
    projectApi
      .listAll()
      .then((res) => setProjects(res.data || []))
      .catch(() => undefined);
  }, []);

  function openCreate() {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({
      nodes: DEFAULT_NODES,
      edges: DEFAULT_EDGES,
    });
    setModalOpen(true);
  }

  function openEdit(record: WorkflowDefinition) {
    setEditing(record);
    form.setFieldsValue({
      name: record.name,
      description: record.description || '',
      project_id: record.project_id,
      nodes: formatJson(record.nodes, '[]'),
      edges: formatJson(record.edges, '[]'),
    });
    setModalOpen(true);
  }

  function appendNodeTemplate(templateValue: string) {
    const template = NODE_TEMPLATES.find((item) => item.value === templateValue);
    if (!template) return;
    const current = form.getFieldValue('nodes') || '[]';
    try {
      const parsed = JSON.parse(current);
      if (!Array.isArray(parsed)) throw new Error('not array');
      parsed.push(JSON.parse(template.json));
      form.setFieldValue('nodes', JSON.stringify(parsed, null, 2));
    } catch {
      message.warning('当前节点 JSON 不是数组，请先修正后再插入模板');
    }
  }

  async function handleSubmit() {
    try {
      const values = await form.validateFields();
      let nodes: unknown;
      let edges: unknown;
      try {
        nodes = JSON.parse(values.nodes || '[]');
      } catch (e: any) {
        message.error(`节点 JSON 解析失败：${e.message}`);
        return;
      }
      try {
        edges = JSON.parse(values.edges || '[]');
      } catch (e: any) {
        message.error(`连线 JSON 解析失败：${e.message}`);
        return;
      }
      if (!Array.isArray(nodes) || !Array.isArray(edges)) {
        message.error('nodes 与 edges 必须是 JSON 数组');
        return;
      }
      setSaving(true);
      if (editing) {
        await workflowApi.update(editing.id, {
          name: values.name,
          description: values.description || null,
          project_id: values.project_id || null,
          nodes,
          edges,
        });
        message.success('更新成功');
      } else {
        await workflowApi.create({
          name: values.name,
          description: values.description || null,
          project_id: values.project_id || null,
          nodes,
          edges,
        });
        message.success('创建成功');
      }
      setModalOpen(false);
      await loadWorkflows();
    } catch (e: any) {
      if (e?.errorFields) return;
      message.error(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  }

  async function handlePublish(record: WorkflowDefinition) {
    try {
      await workflowApi.publish(record.id);
      message.success(`已发布 v${record.version + 1}`);
      await loadWorkflows();
    } catch (e: any) {
      message.error(e.message || '发布失败');
    }
  }

  async function handleRun(record: WorkflowDefinition) {
    let context: Record<string, unknown> = {};
    if (runContext.trim()) {
      try {
        const parsed = JSON.parse(runContext);
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          message.error('运行上下文必须是 JSON 对象');
          return;
        }
        context = parsed;
      } catch (e: any) {
        message.error(`运行上下文 JSON 解析失败：${e.message}`);
        return;
      }
    }
    setRunningId(record.id);
    try {
      const res = await workflowApi.run(record.id, context);
      setRunResult({ workflow: record, run: res.data });
      message.success(res.data?.status === 'succeeded' ? '运行成功' : '运行失败');
    } catch (e: any) {
      message.error(e.message || '运行失败');
    } finally {
      setRunningId(null);
    }
  }

  async function handleDelete(id: string) {
    try {
      await workflowApi.remove(id);
      message.success('删除成功');
      if (runResult?.workflow.id === id) setRunResult(null);
      await loadWorkflows();
    } catch (e: any) {
      message.error(e.message || '删除失败');
    }
  }

  return (
    <div className="at-shell">
      <header className="at-header">
        <div className="at-header-main">
          <h1 className="at-title">DAG 工作流</h1>
          <p className="at-subtitle">
            用节点与连线编排接口测试步骤，发布后立即运行并查看每个节点的真实状态与耗时
          </p>
        </div>
        <div className="at-header-actions">
          <Button icon={<ReloadOutlined />} onClick={() => loadWorkflows()}>
            刷新
          </Button>
          <Button
            type="primary"
            className="at-btn-primary"
            icon={<PlusOutlined />}
            onClick={openCreate}
            data-testid="workflow-create-btn"
          >
            新建工作流
          </Button>
        </div>
      </header>

      <section className="at-card">
        <div className="at-card-header">
          <h2 className="at-card-title">
            <BranchesOutlined /> 工作流列表
          </h2>
          <div className="at-card-meta">
            <span>共 {total} 个工作流</span>
          </div>
        </div>
        <div className="at-table-wrap">
          <Table
            rowKey="id"
            size="middle"
            loading={loading}
            dataSource={workflows}
            pagination={false}
            locale={{ emptyText: <Empty description="暂无工作流" /> }}
            columns={[
              { title: '名称', dataIndex: 'name', ellipsis: true },
              {
                title: '状态',
                dataIndex: 'status',
                width: 100,
                render: (s: string) => (
                  <Tag color={s === 'published' ? 'green' : s === 'deprecated' ? 'red' : 'default'}>
                    {s}
                  </Tag>
                ),
              },
              {
                title: '版本',
                dataIndex: 'version',
                width: 70,
                render: (v: number) => `v${v}`,
              },
              {
                title: '节点数',
                width: 80,
                render: (_: unknown, r: WorkflowDefinition) => r.nodes?.length || 0,
              },
              {
                title: '操作',
                width: 360,
                render: (_: unknown, record: WorkflowDefinition) => (
                  <Space wrap>
                    <Button
                      size="small"
                      icon={<EditOutlined />}
                      onClick={() => openEdit(record)}
                    >
                      编辑
                    </Button>
                    <Button
                      size="small"
                      icon={<ThunderboltOutlined />}
                      disabled={record.status === 'published'}
                      onClick={() => void handlePublish(record)}
                    >
                      发布
                    </Button>
                    <Button
                      size="small"
                      type="primary"
                      icon={<CaretRightOutlined />}
                      loading={runningId === record.id}
                      onClick={() => void handleRun(record)}
                      data-testid="workflow-run-btn"
                    >
                      立即运行
                    </Button>
                    <Popconfirm
                      title="确认删除该工作流？"
                      onConfirm={() => void handleDelete(record.id)}
                    >
                      <Button size="small" danger icon={<DeleteOutlined />}>
                        删除
                      </Button>
                    </Popconfirm>
                  </Space>
                ),
              },
            ]}
          />
        </div>
      </section>

      <section className="at-card">
        <div className="at-card-header">
          <h2 className="at-card-title">
            <CaretRightOutlined /> 运行与节点结果
          </h2>
          <div className="at-card-meta">
            <span>运行上下文（JSON 对象，可选）</span>
            <Input
              size="small"
              style={{ width: 260 }}
              placeholder='{"flag": "ok"}'
              value={runContext}
              onChange={(e) => setRunContext(e.target.value)}
              data-testid="workflow-run-context"
            />
          </div>
        </div>
        <div className="at-section">
          {!runResult ? (
            <Empty description="在上方列表点击「立即运行」查看结果" />
          ) : (
            <div data-testid="workflow-run-result">
              <Space wrap style={{ marginBottom: 10 }}>
                <Tag color={runResult.run.status === 'succeeded' ? 'green' : 'red'}>
                  {runResult.run.status === 'succeeded' ? '运行成功' : '运行失败'}
                </Tag>
                <span>
                  {runResult.workflow.name} · v{runResult.run.workflow_version ?? '-'}
                </span>
                <span>状态：{runResult.run.status}</span>
                {runDurationMs(runResult.run) !== null && (
                  <span>总耗时：{runDurationMs(runResult.run)} ms</span>
                )}
              </Space>
              {runResult.run.error_message && (
                <div style={{ color: '#be123c', marginBottom: 8, fontSize: 12 }}>
                  {runResult.run.error_message}
                </div>
              )}
              {(runResult.run.node_results || []).length > 0 && (
                <Table
                  rowKey={(row) => `${row.node_id}`}
                  size="small"
                  pagination={false}
                  dataSource={runResult.run.node_results || []}
                  columns={[
                    { title: '节点', dataIndex: 'node_id', width: 110 },
                    { title: '类型', dataIndex: 'node_type', width: 120 },
                    {
                      title: '状态',
                      dataIndex: 'status',
                      width: 100,
                      render: (s: string) => <Tag color={nodeStatusColor(s)}>{s}</Tag>,
                    },
                    {
                      title: '耗时(ms)',
                      dataIndex: 'duration_ms',
                      width: 100,
                      render: (v: number) => (typeof v === 'number' ? Math.round(v * 100) / 100 : '-'),
                    },
                    {
                      title: '错误',
                      dataIndex: 'error',
                      render: (e?: string | null) => e || '-',
                    },
                  ]}
                />
              )}
            </div>
          )}
        </div>
      </section>

      <Modal
        title={editing ? '编辑工作流' : '新建工作流'}
        open={modalOpen}
        onOk={handleSubmit}
        confirmLoading={saving}
        onCancel={() => setModalOpen(false)}
        width={760}
        destroyOnHidden
      >
        <Form form={form} layout="vertical">
          <Form.Item
            name="name"
            label="名称"
            rules={[{ required: true, message: '请输入工作流名称' }]}
          >
            <Input placeholder="如：订单冒烟链路" data-testid="workflow-name-input" />
          </Form.Item>
          <Form.Item name="description" label="描述">
            <Input placeholder="工作流描述（可选）" />
          </Form.Item>
          <Form.Item name="project_id" label="所属项目">
            <Select
              allowClear
              placeholder="选择项目（可选）"
              options={projects.map((p) => ({ label: p.name, value: p.id }))}
            />
          </Form.Item>
          <Form.Item label="插入节点模板">
            <Space wrap>
              {NODE_TEMPLATES.map((tpl) => (
                <Button
                  key={tpl.value}
                  size="small"
                  onClick={() => appendNodeTemplate(tpl.value)}
                >
                  + {tpl.label}
                </Button>
              ))}
            </Space>
          </Form.Item>
          <Form.Item
            name="nodes"
            label="节点定义（JSON 数组）"
            rules={[{ validator: jsonFormValidator('节点定义', { expectedType: 'array' }) }]}
          >
            <JsonEditor
              rows={10}
              expectedType="array"
              placeholder="节点 JSON 数组"
              data-testid="workflow-nodes-input"
            />
          </Form.Item>
          <Form.Item
            name="edges"
            label="连线定义（JSON 数组，source → target）"
            rules={[{ validator: jsonFormValidator('连线定义', { expectedType: 'array' }) }]}
          >
            <JsonEditor
              rows={4}
              expectedType="array"
              placeholder='[{"source":"n1","target":"n2"}]'
              data-testid="workflow-edges-input"
            />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
