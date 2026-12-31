import { useEffect, useState } from 'react';
import {
  Table,
  Button,
  Modal,
  Form,
  Input,
  InputNumber,
  Select,
  Divider,
  Space,
  message,
  Popconfirm,
  Tag,
  Switch,
  Alert,
  Typography,
} from 'antd';
import {
  PlusOutlined,
  EditOutlined,
  DeleteOutlined,
  ReloadOutlined,
  LinkOutlined,
} from '@ant-design/icons';
import { environmentApi } from '../services/api';
import type { DatabaseProbeResult } from '../services/api';
import type { DbConfig, Environment, EnvironmentCreate } from '../types';
import JsonEditor from '../components/JsonEditor';
import { jsonFormValidator, parseJsonText } from '../utils/json';

const { Text } = Typography;

// 校验 Base URL 是否为合法的 http/https 地址（支持域名与 IP）
function isValidHttpUrl(url: string): boolean {
  if (!url) return false;
  try {
    const parsed = new URL(url.trim());
    return (parsed.protocol === 'http:' || parsed.protocol === 'https:') && Boolean(parsed.hostname);
  } catch {
    return false;
  }
}

const DB_TYPE_OPTIONS = [
  { label: 'MySQL', value: 'mysql' },
  { label: '达梦数据库 (DM)', value: 'dm' },
  { label: 'SQLite', value: 'sqlite' },
  { label: 'PostgreSQL', value: 'postgresql' },
];

const DB_DEFAULT_PORTS: Record<string, number | undefined> = {
  mysql: 3306,
  dm: 5236,
  oracle: 1521,
  postgresql: 5432,
  sqlite: undefined,
};

/** 兼容旧数据中的 postgres 写法 */
function normalizeDbType(dbType?: string): NonNullable<DbConfig['db_type']> {
  if (dbType === 'postgres') return 'postgresql';
  return (dbType || 'mysql') as NonNullable<DbConfig['db_type']>;
}

export default function EnvironmentsPage() {
  const [data, setData] = useState<Environment[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [searchName, setSearchName] = useState('');
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Environment | null>(null);
  const [form] = Form.useForm();
  const dbType = Form.useWatch('db_type', form) as string | undefined;
  const [testingDb, setTestingDb] = useState(false);
  const [dbProbeResult, setDbProbeResult] = useState<DatabaseProbeResult | null>(
    null
  );

  // Cookie 管理
  const [cookies, setCookies] = useState<Environment['cookies']>([]);
  const [cookieModalOpen, setCookieModalOpen] = useState(false);
  const [editingCookieIdx, setEditingCookieIdx] = useState<number | null>(null);
  const [cookieForm] = Form.useForm();

  async function loadData(p = page, ps = pageSize, name = searchName) {
    setLoading(true);
    try {
      const res = await environmentApi.list({ page: p, page_size: ps, name });
      setData(res.data || []);
      setTotal(res.total);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadData(1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function openCreate() {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({
      is_active: true,
      allow_private: false,
      variables: '{}',
      db_type: 'mysql',
      db_host: '',
      db_port: 3306,
      db_database: '',
      db_user: '',
      db_password: '',
    });
    setCookies([]);
    setDbProbeResult(null);
    setModalOpen(true);
  }

  function openEdit(record: Environment) {
    setEditing(record);
    const cfg = record.db_config || {};
    const storedDbType = normalizeDbType(cfg.db_type);
    form.setFieldsValue({
      ...record,
      variables: JSON.stringify(record.variables || {}, null, 2),
      db_type: storedDbType,
      db_host: cfg.host || '',
      db_port: cfg.port ?? DB_DEFAULT_PORTS[storedDbType] ?? 3306,
      db_database: cfg.database || '',
      db_user: cfg.user || '',
      db_password: cfg.password || '',
    });
    setCookies(record.cookies || []);
    setDbProbeResult(null);
    setModalOpen(true);
  }

  async function handleTestDatabase() {
    const values = form.getFieldsValue();
    if (!values.db_type) {
      message.warning('请先选择数据库类型');
      return;
    }
    setTestingDb(true);
    setDbProbeResult(null);
    try {
      const payload: Record<string, unknown> = {
        db_type: normalizeDbType(values.db_type),
        host: values.db_host || undefined,
        port: values.db_port ?? undefined,
        database: values.db_database || undefined,
        user: values.db_user || undefined,
        password: values.db_password || undefined,
      };
      if (editing?.id) {
        payload.environment_id = editing.id;
      }
      const res = await environmentApi.testDatabase(payload);
      setDbProbeResult(res.data);
    } catch (error: unknown) {
      setDbProbeResult({
        ok: false,
        db_type: values.db_type,
        host: values.db_host || '',
        database: values.db_database || '',
        elapsed_ms: 0,
        hints: ['请求未完成，请检查后端服务是否可用'],
        error_message: error instanceof Error ? error.message : '未知错误',
      });
    } finally {
      setTestingDb(false);
    }
  }

  async function handleSubmit() {
    try {
      const values = await form.validateFields();
      if (!isValidHttpUrl(values.base_url)) {
        message.error('Base URL 必须是合法的 http:// 或 https:// 地址（如 https://api.example.com 或 http://192.168.1.1:8080）');
        return;
      }
      const variables = parseJsonText(values.variables, '环境变量', {
        expectedType: 'object',
      }) as Record<string, unknown>;
      // 打包数据库配置：仅在填写了关键字段时才提交 db_config
      let db_config: EnvironmentCreate['db_config'] = null;
      if (values.db_database || values.db_host) {
        db_config = {
          db_type: normalizeDbType(values.db_type),
          host: values.db_host || undefined,
          port: values.db_port ?? undefined,
          database: values.db_database || undefined,
          user: values.db_user || undefined,
          password: values.db_password || undefined,
        };
      }
      const payload: EnvironmentCreate = {
        name: values.name,
        base_url: values.base_url,
        description: values.description,
        variables,
        db_config,
        cookies: cookies ?? [],
        allow_private: Boolean(values.allow_private),
      };
      if (editing) {
        await environmentApi.update(editing.id, payload);
        message.success('更新成功');
      } else {
        await environmentApi.create(payload);
        message.success('创建成功');
      }
      setModalOpen(false);
      loadData();
    } catch (e: any) {
      if (e.errorFields) return;
      message.error(e.message);
    }
  }

  async function handleDelete(id: string) {
    try {
      await environmentApi.delete(id);
      message.success('删除成功');
      loadData();
    } catch (e: any) {
      message.error(e.message);
    }
  }

  // ---- Cookie 管理 ----
  function openCookieCreate() {
    setEditingCookieIdx(null);
    cookieForm.resetFields();
    cookieForm.setFieldsValue({ path: '/', domain: '' });
    setCookieModalOpen(true);
  }

  function openCookieEdit(idx: number) {
    setEditingCookieIdx(idx);
    const c = cookies![idx];
    cookieForm.setFieldsValue({
      name: c.name,
      value: c.value,
      domain: c.domain || '',
      path: c.path || '/',
    });
    setCookieModalOpen(true);
  }

  async function handleCookieSubmit() {
    try {
      const values = await cookieForm.validateFields();
      const cookie: NonNullable<Environment['cookies']>[number] = {
        name: values.name,
        value: values.value,
        domain: values.domain || undefined,
        path: values.path || undefined,
      };
      if (editingCookieIdx !== null) {
        const next = [...(cookies || [])];
        next[editingCookieIdx] = cookie;
        setCookies(next);
      } else {
        setCookies([...(cookies || []), cookie]);
      }
      setCookieModalOpen(false);
    } catch (e: any) {
      if (e.errorFields) return;
    }
  }

  function handleCookieDelete(idx: number) {
    setCookies((cookies || []).filter((_, i) => i !== idx));
  }

  return (
    <div>
      <div style={{ marginBottom: 16, display: 'flex', justifyContent: 'space-between' }}>
        <Space>
          <Input.Search
            placeholder="搜索环境名称"
            allowClear
            style={{ width: 240 }}
            onSearch={(v) => {
              setSearchName(v);
              setPage(1);
              loadData(1, pageSize, v);
            }}
          />
          <Button icon={<ReloadOutlined />} onClick={() => loadData()}>
            刷新
          </Button>
        </Space>
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate} data-testid="create-env-btn">
          新建环境
        </Button>
      </div>

      <Table
        dataSource={data}
        rowKey="id"
        loading={loading}
        data-testid="env-table"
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
        columns={[
          { title: '名称', dataIndex: 'name', width: 150 },
          { title: 'Base URL', dataIndex: 'base_url', ellipsis: true },
          { title: '描述', dataIndex: 'description', ellipsis: true },
          {
            title: '内网',
            dataIndex: 'allow_private',
            width: 90,
            render: (v: boolean) =>
              v ? <Tag color="orange">已放行</Tag> : <Tag>拒绝</Tag>,
          },
          {
            title: '状态',
            dataIndex: 'is_active',
            width: 80,
            render: (v: boolean) =>
              v ? <Tag color="green">启用</Tag> : <Tag>禁用</Tag>,
          },
          {
            title: '创建时间',
            dataIndex: 'created_at',
            width: 180,
            render: (t: string) => new Date(t).toLocaleString('zh-CN'),
          },
          {
            title: '操作',
            width: 150,
            render: (_, record) => (
              <Space>
                <Button
                  size="small"
                  icon={<EditOutlined />}
                  onClick={() => openEdit(record)}
                >
                  编辑
                </Button>
                <Popconfirm
                  title="确认删除？"
                  onConfirm={() => handleDelete(record.id)}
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

      <Modal
        title={editing ? '编辑环境' : '新建环境'}
        open={modalOpen}
        onOk={handleSubmit}
        onCancel={() => setModalOpen(false)}
        width={600}
        destroyOnHidden
      >
        <Form form={form} layout="vertical">
          <Form.Item
            name="name"
            label="环境名称"
            rules={[{ required: true, message: '请输入环境名称' }]}
          >
            <Input placeholder="如：dev / staging / prod" />
          </Form.Item>
          <Form.Item
            name="base_url"
            label="Base URL"
            rules={[
              { required: true, message: '请输入 Base URL' },
              {
                validator: (_, value) =>
                  !value || isValidHttpUrl(value)
                    ? Promise.resolve()
                    : Promise.reject(
                        new Error('请输入合法的 http:// 或 https:// 地址（如 https://api.example.com 或 http://192.168.1.1:8080）')
                      ),
              },
            ]}
            extra="支持域名或 IP 地址格式（如 https://api.example.com 或 http://192.168.1.1:8080）"
          >
            <Input placeholder="https://api.example.com 或 http://192.168.1.1:8080" data-testid="base-url-input" />
          </Form.Item>
          <Form.Item name="description" label="描述">
            <Input placeholder="环境描述（可选）" />
          </Form.Item>
          <Form.Item
            name="allow_private"
            label="允许访问内网地址"
            valuePropName="checked"
            tooltip="开启后，使用该环境执行的接口可以请求 192.168.x.x、10.x.x.x 等内网地址"
            extra="仅对使用本环境的用例生效；不勾选则遵循全局 SSRF 策略"
          >
            <Switch size="small" />
          </Form.Item>
          <Form.Item
            name="variables"
            label="环境变量（JSON）"
            rules={[{ validator: jsonFormValidator('环境变量', { expectedType: 'object' }) }]}
          >
            <JsonEditor
              rows={4}
              expectedType="object"
              placeholder='{"token": "xxx", "db_url": "mysql://..."}'
            />
          </Form.Item>

          <Divider titlePlacement="left" plain>
            数据库配置
          </Divider>
          <Form.Item name="db_type" label="数据库类型">
            <Select
              data-testid="db-type-select"
              options={DB_TYPE_OPTIONS}
              onChange={(value: string) => {
                // 切换类型时带出该数据库的默认端口，仍可手动修改
                form.setFieldValue('db_port', DB_DEFAULT_PORTS[value]);
              }}
            />
          </Form.Item>
          {dbType === 'dm' && (
            <div style={{ marginTop: -16, marginBottom: 16, color: '#64748b', fontSize: 12 }}>
              达梦默认端口 5236；实例内通常只有一个库，模式名一般与登录用户一致。
            </div>
          )}
          <Space style={{ width: '100%' }} size="middle">
            <Form.Item name="db_host" label="主机地址" style={{ flex: 1, minWidth: 240 }}>
              <Input
                data-testid="db-host-input"
                placeholder={
                  dbType === 'dm' ? '如 127.0.0.1' : '如 127.0.0.1（SQLite 可留空）'
                }
              />
            </Form.Item>
            <Form.Item name="db_port" label="端口" style={{ width: 120 }}>
              <InputNumber
                data-testid="db-port-input"
                min={1}
                max={65535}
                style={{ width: '100%' }}
                placeholder={String(DB_DEFAULT_PORTS[dbType || 'mysql'] ?? '端口')}
              />
            </Form.Item>
          </Space>
          <Form.Item name="db_database" label="数据库名">
            <Input
              placeholder={
                dbType === 'dm'
                  ? '可选（模式名通常与登录用户一致）'
                  : '如 app_db（SQLite 可填文件路径）'
              }
            />
          </Form.Item>
          <Space style={{ width: '100%' }} size="middle">
            <Form.Item name="db_user" label="用户名" style={{ flex: 1, minWidth: 200 }}>
              <Input placeholder="如 root" />
            </Form.Item>
            <Form.Item name="db_password" label="密码" style={{ flex: 1, minWidth: 200 }}>
              <Input.Password placeholder="数据库密码" />
            </Form.Item>
          </Space>
          <Form.Item label="连接检查" style={{ marginBottom: 12 }}>
            <Space>
              <Button
                icon={<LinkOutlined />}
                loading={testingDb}
                onClick={handleTestDatabase}
                data-testid="db-test-btn"
              >
                测试连接
              </Button>
              <Text type="secondary" style={{ fontSize: 12 }}>
                使用当前填写的参数实际连一次库
              </Text>
            </Space>
          </Form.Item>
          {dbProbeResult && (
            <Alert
              style={{ marginBottom: 16 }}
              type={dbProbeResult.ok ? 'success' : 'error'}
              showIcon
              data-testid="db-test-result"
              message={
                dbProbeResult.ok
                  ? `连接成功（${dbProbeResult.elapsed_ms} ms）`
                  : `连接失败：${dbProbeResult.error_message || '未知错误'}`
              }
              description={
                dbProbeResult.ok ? (
                  <span>
                    版本：{dbProbeResult.version || '未知'}
                    {dbProbeResult.object_count != null
                      ? ` · 可访问对象：${dbProbeResult.object_count} 个`
                      : ''}
                  </span>
                ) : (
                  <ul style={{ margin: 0, paddingLeft: 18 }}>
                    {dbProbeResult.hints.map((hint) => (
                      <li key={hint}>{hint}</li>
                    ))}
                  </ul>
                )
              }
            />
          )}

          <Divider titlePlacement="left" plain>
            Cookie 管理
          </Divider>
          <div style={{ marginBottom: 8 }}>
            <Button icon={<PlusOutlined />} onClick={openCookieCreate} size="small">
              新增 Cookie
            </Button>
          </div>
          <Table
            dataSource={cookies || []}
            rowKey={(record) =>
              `${record.name}-${record.domain || ''}-${record.path || ''}`
            }
            pagination={false}
            size="small"
            locale={{ emptyText: '暂无 Cookie' }}
            columns={[
              {
                title: '名称',
                dataIndex: 'name',
                width: 160,
                render: (v: string) => <code style={{ fontWeight: 600 }}>{v}</code>,
              },
              {
                title: '值',
                dataIndex: 'value',
                ellipsis: true,
                render: (v: string) => <code>{v}</code>,
              },
              {
                title: '域名',
                dataIndex: 'domain',
                width: 160,
                render: (v: string) => v || '-',
              },
              {
                title: '路径',
                dataIndex: 'path',
                width: 100,
                render: (v: string) => v || '-',
              },
              {
                title: '操作',
                width: 140,
                render: (_, _c, idx) => (
                  <Space>
                    <Button
                      size="small"
                      type="link"
                      icon={<EditOutlined />}
                      onClick={() => openCookieEdit(idx)}
                    >
                      编辑
                    </Button>
                    <Popconfirm title="确认删除该 Cookie？" onConfirm={() => handleCookieDelete(idx)}>
                      <Button size="small" type="link" danger icon={<DeleteOutlined />}>
                        删除
                      </Button>
                    </Popconfirm>
                  </Space>
                ),
              },
            ]}
          />
        </Form>
      </Modal>

      <Modal
        title={editingCookieIdx !== null ? '编辑 Cookie' : '新增 Cookie'}
        open={cookieModalOpen}
        onOk={handleCookieSubmit}
        onCancel={() => setCookieModalOpen(false)}
        width={480}
        destroyOnHidden
      >
        <Form form={cookieForm} layout="vertical">
          <Form.Item
            name="name"
            label="名称"
            rules={[{ required: true, message: '请输入 Cookie 名称' }]}
          >
            <Input placeholder="如 token" />
          </Form.Item>
          <Form.Item
            name="value"
            label="值"
            rules={[{ required: true, message: '请输入 Cookie 值' }]}
          >
            <Input placeholder="Cookie 值" />
          </Form.Item>
          <Space style={{ width: '100%' }} size="middle">
            <Form.Item name="domain" label="域名" style={{ flex: 1, minWidth: 200 }}>
              <Input placeholder="如 .example.com（可选）" />
            </Form.Item>
            <Form.Item name="path" label="路径" style={{ flex: 1, minWidth: 160 }}>
              <Input placeholder="如 /（可选）" />
            </Form.Item>
          </Space>
        </Form>
      </Modal>
    </div>
  );
}
