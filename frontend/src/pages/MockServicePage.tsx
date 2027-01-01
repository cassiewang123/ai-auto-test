import { useEffect, useState } from 'react';
import {
  Card,
  Table,
  Tag,
  Space,
  Button,
  Input,
  Select,
  Modal,
  Form,
  message,
  Popconfirm,
  Switch,
  Tooltip,
  Empty,
  InputNumber,
} from 'antd';
import {
  PlusOutlined,
  EditOutlined,
  DeleteOutlined,
  ReloadOutlined,
  BlockOutlined,
  CopyOutlined,
  LinkOutlined,
} from '@ant-design/icons';
import { mockApi, projectApi } from '../services/api';
import type { Project } from '../types';
import JsonEditor from '../components/JsonEditor';
import { jsonFormValidator, parseJsonText } from '../utils/json';
import { useCopyToClipboard } from '../hooks/useCopyToClipboard';

const { TextArea } = Input;

const methodColor: Record<string, string> = {
  GET: 'blue',
  POST: 'green',
  PUT: 'orange',
  PATCH: 'gold',
  DELETE: 'red',
};

const METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'];

// 构建 Mock 访问地址（公开免 JWT 入口，直接指向后端可达地址）
// 优先使用 VITE_API_BASE_URL / VITE_MOCK_BASE_URL（完整后端源地址），
// 否则回落到当前页面源（开发环境由 Vite 代理 /api/v1 转发到后端）。
export function buildMockUrl(path: string): string {
  const cleanPath = (path || '').replace(/^\//, '');
  const env = (import.meta as any).env || {};
  const configuredBase = String(
    env.VITE_MOCK_BASE_URL || env.VITE_API_BASE_URL || ''
  ).replace(/\/$/, '');
  const apiBase = configuredBase
    ? `${configuredBase}/api/v1`
    : '/api/v1';
  const absoluteBase = apiBase.startsWith('http')
    ? apiBase
    : `${window.location.origin}${apiBase}`;
  return `${absoluteBase}/mock/${cleanPath}`;
}

export default function MockServicePage() {
  const [data, setData] = useState<any[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  const [projects, setProjects] = useState<Project[]>([]);

  // 新建/编辑
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<any>(null);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm();
  const { copy } = useCopyToClipboard();

  async function loadData(p = page, ps = pageSize) {
    setLoading(true);
    try {
      const res = await mockApi.list({ page: p, page_size: ps });
      setData(res.data || []);
      setTotal(res.total);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  }

  async function loadProjects() {
    try {
      const res = await projectApi.listAll();
      setProjects(res.data || []);
    } catch (e: any) {
      message.error(e.message);
    }
  }

  useEffect(() => {
    loadData(1);
    loadProjects();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function openCreate() {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({
      method: 'GET',
      status_code: 200,
      delay_ms: 0,
      response_headers: '{\n  "Content-Type": "application/json"\n}',
      response_body: '{\n  \n}',
      is_enabled: true,
    });
    setModalOpen(true);
  }

  function openEdit(record: any) {
    setEditing(record);
    form.setFieldsValue({
      name: record.name,
      method: record.method,
      path: record.path,
      status_code: record.status_code,
      delay_ms: record.delay_ms ?? 0,
      response_headers:
        typeof record.response_headers === 'string'
          ? record.response_headers
          : JSON.stringify(record.response_headers || {}, null, 2),
      response_body:
        typeof record.response_body === 'string'
          ? record.response_body
          : JSON.stringify(record.response_body || {}, null, 2),
      project_id: record.project_id,
      is_enabled: record.is_enabled ?? true,
      description: record.description,
    });
    setModalOpen(true);
  }

  async function handleSubmit() {
    try {
      const values = await form.validateFields();
      setSaving(true);
      // 校验 JSON
      let responseHeaders: Record<string, unknown> = {};
      let responseBody = '';
      responseHeaders = parseJsonText(values.response_headers, '响应头', {
        expectedType: 'object',
      }) as Record<string, unknown>;
      // 响应体允许是任意 JSON 或纯文本；接口字段为字符串，JSON 需重新序列化
      const rawBody = values.response_body;
      if (typeof rawBody === 'string' && rawBody.trim()) {
        try {
          responseBody = JSON.stringify(JSON.parse(rawBody));
        } catch {
          responseBody = rawBody;
        }
      }
      // 高级字段：仅当表单有值时提交，避免部分编辑误清空其它高级配置
      let matchRules: Record<string, unknown> | undefined;
      if (values.match_rules && String(values.match_rules).trim()) {
        matchRules = parseJsonText(values.match_rules, '匹配规则', {
          expectedType: 'object',
        }) as Record<string, unknown>;
      }
      const faultValues = values.fault_injection || {};
      const faultInjection = {
        delay_ms: Number(faultValues.delay_ms ?? 0),
        error_rate: Number(faultValues.error_rate ?? 0),
        error_status: Number(faultValues.error_status ?? 500),
        timeout: Boolean(faultValues.timeout),
        disconnect: Boolean(faultValues.disconnect),
      };
      const payload: any = {
        name: values.name,
        method: values.method,
        path: values.path,
        status_code: values.status_code,
        delay_ms: values.delay_ms ?? 0,
        response_headers: responseHeaders,
        response_body: responseBody,
        project_id: values.project_id || null,
        is_enabled: values.is_enabled ?? true,
        description: values.description,
        priority: Number(values.priority ?? 0),
        response_template: values.response_template || null,
        match_rules: matchRules ?? null,
        fault_injection: faultInjection,
      };
      if (editing) {
        await mockApi.update(editing.id, payload);
        message.success('更新成功');
      } else {
        await mockApi.create(payload);
        message.success('创建成功');
      }
      setModalOpen(false);
      loadData();
    } catch (e: any) {
      if (e.errorFields) return;
      message.error(e.message);
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(id: string) {
    try {
      await mockApi.delete(id);
      message.success('删除成功');
      loadData();
    } catch (e: any) {
      message.error(e.message);
    }
  }

  async function handleToggle(record: any) {
    try {
      await mockApi.toggle(record.id);
      message.success(record.is_enabled ? '已禁用' : '已启用');
      loadData();
    } catch (e: any) {
      message.error(e.message);
    }
  }

  // 监听路径变化以实时预览 Mock 访问地址
  const watchPath = Form.useWatch('path', form) || '';

  function handleCopyUrl(path: string) {
    void copy(buildMockUrl(path), {
      successMessage: '已复制 Mock 地址',
      errorMessage: '复制失败，请手动复制',
    });
  }

  const columns = [
    { title: '名称', dataIndex: 'name', width: 150, ellipsis: true },
    {
      title: '方法',
      dataIndex: 'method',
      width: 80,
      render: (m: string) => <Tag color={methodColor[m] || 'default'}>{m}</Tag>,
    },
    { title: '路径', dataIndex: 'path', width: 180, ellipsis: true },
    {
      title: '状态码',
      dataIndex: 'status_code',
      width: 80,
      align: 'center' as const,
      render: (c: number) => c || '-',
    },
    {
      title: '延迟(ms)',
      dataIndex: 'delay_ms',
      width: 90,
      align: 'center' as const,
      render: (d: number) => d || 0,
    },
    {
      title: '启用状态',
      width: 90,
      render: (_: any, record: any) => (
        <Switch
          checked={!!record.is_enabled}
          checkedChildren="启用"
          unCheckedChildren="禁用"
          onChange={() => handleToggle(record)}
        />
      ),
    },
    {
      title: 'Mock 地址',
      width: 220,
      render: (_: any, record: any) => {
        const url = buildMockUrl(record.path);
        return (
          <Space>
            <Tooltip title={url}>
              <span
                style={{
                  color: '#2563eb',
                  fontSize: 12,
                  maxWidth: 160,
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                  display: 'inline-block',
                  verticalAlign: 'middle',
                }}
              >
                {url}
              </span>
            </Tooltip>
            <Button
              size="small"
              type="link"
              icon={<CopyOutlined />}
              onClick={() => handleCopyUrl(record.path)}
            />
          </Space>
        );
      },
    },
    {
      title: '操作',
      width: 160,
      render: (_: any, record: any) => (
        <Space>
          <Button
            size="small"
            icon={<EditOutlined />}
            onClick={() => openEdit(record)}
          >
            编辑
          </Button>
          <Popconfirm
            title="确认删除该 Mock 配置？"
            onConfirm={() => handleDelete(record.id)}
          >
            <Button size="small" danger icon={<DeleteOutlined />}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <div>
      <Card
        title={
          <Space>
            <BlockOutlined />
            <span>Mock 服务</span>
            <span style={{ color: '#6b7280', fontSize: 13, fontWeight: 400 }}>
              共 {total} 个配置
            </span>
          </Space>
        }
        extra={
          <Space>
            <Button icon={<ReloadOutlined />} onClick={() => loadData()}>
              刷新
            </Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
              新建 Mock
            </Button>
          </Space>
        }
      >
        <Table
          dataSource={data}
          rowKey="id"
          loading={loading}
          pagination={{
            current: page,
            pageSize,
            total,
            showSizeChanger: true,
            showTotal: (t) => `共 ${t} 条`,
            onChange: (p, ps) => {
              setPage(p);
              setPageSize(ps);
              loadData(p, ps);
            },
          }}
          columns={columns}
          size="middle"
          locale={{ emptyText: <Empty description="暂无 Mock 配置" /> }}
        />
      </Card>

      {/* 新建/编辑 Modal */}
      <Modal
        title={editing ? '编辑 Mock 配置' : '新建 Mock 配置'}
        open={modalOpen}
        onOk={handleSubmit}
        confirmLoading={saving}
        onCancel={() => setModalOpen(false)}
        width={720}
        destroyOnHidden
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={{
            method: 'GET',
            status_code: 200,
            delay_ms: 0,
            is_enabled: true,
          }}
        >
          <Form.Item
            name="name"
            label="名称"
            rules={[{ required: true, message: '请输入名称' }]}
          >
            <Input placeholder="如：获取用户列表 Mock" />
          </Form.Item>

          <Space style={{ width: '100%' }} size="middle">
            <Form.Item
              name="method"
              label="请求方法"
              rules={[{ required: true, message: '请选择方法' }]}
            >
              <Select
                style={{ width: 140 }}
                options={METHODS.map((m) => ({ label: m, value: m }))}
              />
            </Form.Item>
            <Form.Item
              name="path"
              label="路径"
              rules={[{ required: true, message: '请输入路径' }]}
              style={{ flex: 1, minWidth: 420 }}
              extra={
                <span style={{ color: '#6b7280' }}>
                  如 <code>api/users</code>，访问地址：
                  {buildMockUrl(watchPath)}
                </span>
              }
            >
              <Input placeholder="api/users" prefix={<LinkOutlined />} />
            </Form.Item>
          </Space>

          <Space style={{ width: '100%' }} size="middle">
            <Form.Item
              name="status_code"
              label="状态码"
              rules={[{ required: true, message: '请输入状态码' }]}
            >
              <InputNumber
                style={{ width: 140 }}
                min={100}
                max={599}
                placeholder="200"
              />
            </Form.Item>
            <Form.Item name="delay_ms" label="延迟(ms)" style={{ flex: 1, minWidth: 420 }}>
              <InputNumber
                style={{ width: '100%' }}
                min={0}
                placeholder="0"
              />
            </Form.Item>
          </Space>

          <Form.Item name="project_id" label="所属项目">
            <Select
              allowClear
              placeholder="选择项目（可选）"
              showSearch
              optionFilterProp="label"
              options={projects.map((p) => ({ label: p.name, value: p.id }))}
            />
          </Form.Item>

          <Form.Item
            name="response_headers"
            label="响应头（JSON）"
            rules={[{ validator: jsonFormValidator('响应头', { expectedType: 'object' }) }]}
          >
            <JsonEditor
              rows={3}
              expectedType="object"
              placeholder='{"Content-Type": "application/json"}'
            />
          </Form.Item>

          <Form.Item name="response_body" label="响应体（JSON 或文本）">
            <TextArea rows={6} placeholder='{"code": 0, "data": {}}' />
          </Form.Item>

          <Form.Item
            name="priority"
            label="匹配优先级"
            tooltip="同一方法 + 路径命中多条 Mock 时，数值越大越优先匹配"
            extra="数值越大越优先；0 为默认优先级"
          >
            <InputNumber style={{ width: 140 }} min={0} placeholder="0" data-testid="mock-priority-input" />
          </Form.Item>

          <Form.Item
            name="response_template"
            label="动态响应模板"
            tooltip="支持 {{request.body.field}}、{{request.headers.x-token}}、{{request.query.page}} 变量替换；填写后优先于响应体返回"
            extra={'例如：{"greeting":"hello-{{request.headers.x-token}}"}'}
          >
            <TextArea
              rows={3}
              placeholder='{"greeting":"hello-{{request.headers.x-token}}"}'
              data-testid="mock-response-template-input"
            />
          </Form.Item>

          <Form.Item
            name="match_rules"
            label="请求匹配规则（JSON）"
            rules={[{ validator: jsonFormValidator('匹配规则', { expectedType: 'object' }) }]}
            extra='字段匹配不满足时该 Mock 不命中，如 {"request.headers.x-token": "ok", "request.body.role": "qa"}'
          >
            <JsonEditor
              rows={3}
              expectedType="object"
              placeholder='{"request.body.role": "qa"}'
              data-testid="mock-match-rules"
            />
          </Form.Item>

          <div
            style={{
              border: '1px solid #e6ebf0',
              borderRadius: 8,
              padding: '12px 14px 4px',
              marginBottom: 16,
              background: '#fafbfc',
            }}
          >
            <div style={{ fontWeight: 600, marginBottom: 10 }}>故障注入（已生效）</div>
            <Space style={{ width: '100%' }} size="middle" wrap>
              <Form.Item
                name={['fault_injection', 'delay_ms']}
                label="额外延迟(ms)"
                tooltip="叠加在基础延迟之上，总延迟受 5000ms 上限保护"
              >
                <InputNumber min={0} max={5000} placeholder="0" data-testid="mock-fault-delay-input" />
              </Form.Item>
              <Form.Item
                name={['fault_injection', 'error_rate']}
                label="错误概率 (0~1)"
                tooltip="按概率返回错误状态码，如 0.5 表示约一半请求返回错误"
              >
                <InputNumber min={0} max={1} step={0.1} placeholder="0" data-testid="mock-fault-error-rate-input" />
              </Form.Item>
              <Form.Item
                name={['fault_injection', 'error_status']}
                label="错误状态码"
                tooltip="命中错误概率时返回的状态码"
              >
                <InputNumber min={100} max={599} placeholder="500" data-testid="mock-fault-error-status-input" />
              </Form.Item>
            </Space>
            <Space style={{ width: '100%' }} size="large" wrap>
              <Form.Item
                name={['fault_injection', 'timeout']}
                label="模拟超时"
                valuePropName="checked"
                tooltip="等待上限后返回 504"
              >
                <Switch data-testid="mock-fault-timeout-switch" />
              </Form.Item>
              <Form.Item
                name={['fault_injection', 'disconnect']}
                label="模拟断连"
                valuePropName="checked"
                tooltip="立即返回 502 空响应"
              >
                <Switch data-testid="mock-fault-disconnect-switch" />
              </Form.Item>
            </Space>
          </div>

          <div
            style={{
              marginBottom: 16,
              padding: '10px 12px',
              borderRadius: 8,
              border: '1px dashed #dde3e9',
              background: '#f8fafc',
              color: '#64748b',
              fontSize: 12,
              lineHeight: 1.6,
            }}
          >
            预留未生效能力：stateful_config（状态化场景）、fault_injection.rate_limit（速率限制）
            仅保留数据字段，当前执行引擎未实现、表单不开放配置。
          </div>

          <Form.Item name="is_enabled" label="是否启用">
            <Select
              options={[
                { value: true, label: '启用' },
                { value: false, label: '禁用' },
              ]}
            />
          </Form.Item>

          <Form.Item name="description" label="描述">
            <Input placeholder="Mock 描述（可选）" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
