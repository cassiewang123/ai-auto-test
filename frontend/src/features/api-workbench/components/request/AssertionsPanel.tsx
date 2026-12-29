import { useState } from 'react';
import {
  Alert,
  Button,
  Divider,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  message,
} from 'antd';
import {
  DatabaseOutlined,
  DeleteOutlined,
  EditOutlined,
  ExperimentOutlined,
  PlayCircleOutlined,
  PlusOutlined,
} from '@ant-design/icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { dbAssertionApi } from '../../../../services/api';
import {
  ASSERTION_OPERATORS,
  ASSERTION_TYPES,
  assertionDefaults,
  assertionTypeMeta,
} from '../../../../utils/assertions';
import type { Environment } from '../../../../types';
import type { AssertionDraftRow } from '../../store/types';
import { createAssertionDraftRow } from '../../utils/draftMapper';
import { workbenchQueryKeys } from '../../hooks/useApiTreeQuery';

export interface AssertionsPanelProps {
  caseId?: string;
  environmentId?: string | null;
  environments?: Environment[];
  assertions: AssertionDraftRow[];
  onChange: (assertions: AssertionDraftRow[]) => void;
}

const TEMPLATES = [
  { label: '状态码 = 200', type: 'status_code', expression: '', operator: 'eq', expected_text: '200' },
  { label: '业务状态成功', type: 'business_status', expression: '', operator: 'eq', expected_text: 'passed' },
  { label: '业务码 $.code = 0', type: 'json_path', expression: '$.code', operator: 'eq', expected_text: '0' },
  { label: '耗时 ≤ 1s', type: 'response_time', expression: '', operator: 'le', expected_text: '1.0' },
  { label: '响应包含指定文本', type: 'json_path', expression: '$.', operator: 'contains', expected_text: '' },
  { label: '响应头存在', type: 'header', expression: 'Content-Type', operator: 'contains', expected_text: '' },
  {
    label: 'JSON Schema 校验',
    type: 'json_schema',
    expression: '',
    operator: 'eq',
    expected_text: '{\n  "type": "object"\n}',
  },
];

const DB_OPERATORS = [
  { label: 'count (行数等于)', value: 'count' },
  { label: 'exists (字段存在)', value: 'exists' },
  { label: 'equals (等于)', value: 'equals' },
  { label: 'contains (包含)', value: 'contains' },
  { label: 'greater_than (大于)', value: 'greater_than' },
  { label: 'less_than (小于)', value: 'less_than' },
];

function parseExpectedValue(raw: unknown): unknown {
  if (raw === undefined || raw === null || String(raw).trim() === '') {
    return null;
  }
  const num = Number(raw);
  return Number.isNaN(num) ? String(raw) : num;
}

export default function AssertionsPanel({
  caseId,
  environmentId,
  environments = [],
  assertions,
  onChange,
}: AssertionsPanelProps) {
  const queryClient = useQueryClient();
  const [dbModalOpen, setDbModalOpen] = useState(false);
  const [editingDb, setEditingDb] = useState<any | null>(null);
  const [dbSaving, setDbSaving] = useState(false);
  const [dbForm] = Form.useForm();
  const [testingDbId, setTestingDbId] = useState<string | null>(null);
  const [modalTestEnvId, setModalTestEnvId] = useState<string>('');
  const [modalTestResult, setModalTestResult] = useState<any | null>(null);
  const [modalTesting, setModalTesting] = useState(false);

  const dbAssertionsQuery = useQuery({
    queryKey: workbenchQueryKeys.dbAssertions(caseId || ''),
    queryFn: async () => {
      const res = await dbAssertionApi.list(caseId!);
      return Array.isArray(res?.data) ? res.data : [];
    },
    enabled: Boolean(caseId),
  });

  const updateRow = (id: string, patch: Partial<AssertionDraftRow>) => {
    onChange(assertions.map((a) => (a.id === id ? { ...a, ...patch } : a)));
  };

  function openDbCreate() {
    setEditingDb(null);
    dbForm.resetFields();
    dbForm.setFieldsValue({
      operator: 'equals',
      is_active: true,
    });
    setModalTestEnvId(environmentId || '');
    setModalTestResult(null);
    setDbModalOpen(true);
  }

  function openDbEdit(record: any) {
    setEditingDb(record);
    const expected = record.expected_result || {};
    dbForm.resetFields();
    dbForm.setFieldsValue({
      name: record.name,
      sql_template: record.sql_template,
      operator: expected.operator || 'equals',
      field: expected.field ?? '',
      value: expected.value !== undefined && expected.value !== null ? String(expected.value) : '',
      is_active: record.is_active ?? true,
    });
    setModalTestEnvId(environmentId || '');
    setModalTestResult(null);
    setDbModalOpen(true);
  }

  async function handleSaveDbAssertion() {
    if (!caseId) return;
    try {
      const values = await dbForm.validateFields();
      setDbSaving(true);
      const expected_result: Record<string, unknown> = {
        operator: values.operator || 'equals',
        field: String(values.field || '').trim() || null,
        value: parseExpectedValue(values.value),
      };
      const payload = {
        test_case_id: caseId,
        name: values.name,
        sql_template: values.sql_template,
        expected_result,
        is_active: values.is_active ?? true,
      };
      if (editingDb) {
        await dbAssertionApi.update(editingDb.id, payload);
        message.success('数据库断言已更新');
      } else {
        await dbAssertionApi.create(payload);
        message.success('已添加数据库断言');
      }
      setDbModalOpen(false);
      await queryClient.invalidateQueries({
        queryKey: workbenchQueryKeys.dbAssertions(caseId),
      });
    } catch (err: any) {
      if (err?.errorFields) return;
      message.error(err?.message || '保存数据库断言失败');
    } finally {
      setDbSaving(false);
    }
  }

  async function handleTestDbAssertion(id: string) {
    if (!environmentId) {
      message.warning('请先在顶部选择带数据库配置的环境');
      return;
    }
    setTestingDbId(id);
    try {
      const res = await dbAssertionApi.test(id, environmentId, {});
      if (res.data?.passed) {
        message.success(`DB 断言通过（实际: ${JSON.stringify(res.data?.actual)}）`);
      } else {
        message.error(res.data?.message || `DB 断言未通过（实际: ${JSON.stringify(res.data?.actual)}）`);
      }
    } catch (err: any) {
      message.error(err?.message || '执行 DB 断言失败');
    } finally {
      setTestingDbId(null);
    }
  }

  async function handleModalTestDb() {
    if (!editingDb) return;
    if (!modalTestEnvId) {
      message.warning('请先选择测试环境');
      return;
    }
    setModalTesting(true);
    setModalTestResult(null);
    try {
      const res = await dbAssertionApi.test(editingDb.id, modalTestEnvId, {});
      setModalTestResult(res.data);
    } catch (err: any) {
      message.error(err?.message || '执行 DB 断言测试失败');
    } finally {
      setModalTesting(false);
    }
  }

  async function handleDeleteDbAssertion(id: string) {
    if (!caseId) return;
    try {
      await dbAssertionApi.delete(id);
      message.success('已删除数据库断言');
      await queryClient.invalidateQueries({
        queryKey: workbenchQueryKeys.dbAssertions(caseId),
      });
    } catch (err: any) {
      message.error(err?.message || '删除失败');
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <Space size={6} wrap>
        <Button
          size="small"
          type="primary"
          ghost
          icon={<PlusOutlined />}
          onClick={() => onChange([...assertions, createAssertionDraftRow()])}
        >
          添加断言
        </Button>
        {TEMPLATES.map((tpl) => (
          <Button
            key={tpl.label}
            size="small"
            onClick={() =>
              onChange([
                ...assertions,
                createAssertionDraftRow({
                  assertion_type: tpl.type,
                  expression: tpl.expression,
                  operator: tpl.operator,
                  expected_text: tpl.expected_text,
                }),
              ])
            }
          >
            + {tpl.label}
          </Button>
        ))}
      </Space>

      {assertions.length === 0 && (
        <Alert
          type="info"
          showIcon
          title="未配置响应体断言时，执行引擎会自动兜底检测业务状态（flag / success / errorCode / code），避免 HTTP 200 假通过。"
        />
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
        {assertions.map((row) => {
          const meta = assertionTypeMeta(row.assertion_type);
          return (
            <div
              key={row.id}
              style={{
                display: 'grid',
                gridTemplateColumns: '126px minmax(0, 1fr) 100px minmax(0, 1fr) 68px 28px',
                gap: 6,
                alignItems: 'center',
              }}
            >
              <Select
                size="small"
                value={row.assertion_type}
                onChange={(type) => {
                  const defaults = assertionDefaults(type);
                  updateRow(row.id, {
                    assertion_type: type,
                    expression: defaults.expression,
                    operator: defaults.operator,
                    expected_text: defaults.expected_text,
                  });
                }}
                options={ASSERTION_TYPES.map((t) => ({ value: t.value, label: t.label }))}
              />
              <Input
                size="small"
                disabled={!meta.needsExpression}
                value={row.expression}
                onChange={(e) => updateRow(row.id, { expression: e.target.value })}
                placeholder={meta.needsExpression ? '表达式 (如 $.data.id)' : '无需表达式'}
              />
              <Select
                size="small"
                value={row.operator}
                onChange={(operator) => updateRow(row.id, { operator })}
                options={ASSERTION_OPERATORS}
              />
              <Input
                size="small"
                value={row.expected_text}
                onChange={(e) => updateRow(row.id, { expected_text: e.target.value })}
                placeholder="期望值"
              />
              <Select
                size="small"
                value={row.priority}
                onChange={(priority) => updateRow(row.id, { priority })}
                options={['P0', 'P1', 'P2'].map((p) => ({ value: p, label: p }))}
              />
              <Button
                type="text"
                size="small"
                danger
                icon={<DeleteOutlined />}
                onClick={() => onChange(assertions.filter((a) => a.id !== row.id))}
                aria-label="删除断言"
              />
            </div>
          );
        })}
      </div>

      {caseId && (
        <>
          <Divider style={{ margin: '10px 0 4px' }} titlePlacement="start">
            <Space size={6}>
              <DatabaseOutlined />
              <span>数据库断言 ({dbAssertionsQuery.data?.length ?? 0})</span>
            </Space>
          </Divider>
          <div>
            <Button
              size="small"
              icon={<PlusOutlined />}
              onClick={openDbCreate}
              data-testid="wb-add-db-assertion"
            >
              新建 DB 断言
            </Button>
          </div>
          {(dbAssertionsQuery.data?.length ?? 0) > 0 && (
            <Table
              size="small"
              pagination={false}
              rowKey={(r: any) => r.id}
              dataSource={dbAssertionsQuery.data}
              columns={[
                { title: '名称', dataIndex: 'name', width: 140, ellipsis: true },
                {
                  title: 'SQL 模板',
                  dataIndex: 'sql_template',
                  ellipsis: true,
                  render: (val: string) => <code style={{ fontSize: 12 }}>{val}</code>,
                },
                {
                  title: '校验规则',
                  width: 170,
                  render: (_: any, r: any) => {
                    const exp = r.expected_result || {};
                    return (
                      <Tag style={{ margin: 0 }}>
                        {exp.operator || 'equals'}
                        {exp.field ? ` .${exp.field}` : ''}
                        {exp.value !== undefined && exp.value !== null ? ` = ${String(exp.value)}` : ''}
                      </Tag>
                    );
                  },
                },
                {
                  title: '启用',
                  dataIndex: 'is_active',
                  width: 64,
                  render: (active: boolean) => (
                    <Tag color={active !== false ? 'green' : 'default'} style={{ margin: 0 }}>
                      {active !== false ? '是' : '否'}
                    </Tag>
                  ),
                },
                {
                  title: '操作',
                  width: 118,
                  render: (_: any, r: any) => (
                    <Space size={2}>
                      <Button
                        type="link"
                        size="small"
                        icon={<EditOutlined />}
                        aria-label="编辑 DB 断言"
                        data-testid={`wb-edit-db-${r.id}`}
                        onClick={() => openDbEdit(r)}
                      />
                      <Button
                        type="link"
                        size="small"
                        icon={<PlayCircleOutlined />}
                        loading={testingDbId === r.id}
                        aria-label="试跑 DB 断言"
                        onClick={() => void handleTestDbAssertion(r.id)}
                      />
                      <Popconfirm
                        title="删除该 DB 断言？"
                        onConfirm={() => void handleDeleteDbAssertion(r.id)}
                      >
                        <Button type="link" size="small" danger icon={<DeleteOutlined />} />
                      </Popconfirm>
                    </Space>
                  ),
                },
              ]}
            />
          )}
        </>
      )}

      <Modal
        title={editingDb ? '编辑数据库断言' : '新建数据库断言'}
        open={dbModalOpen}
        onCancel={() => setDbModalOpen(false)}
        onOk={() => void handleSaveDbAssertion()}
        confirmLoading={dbSaving}
        okText="保存"
        cancelText="取消"
        width={680}
        destroyOnHidden
      >
        <Form form={dbForm} layout="vertical">
          <Form.Item
            name="name"
            label="断言名称"
            rules={[{ required: true, message: '请输入断言名称' }]}
          >
            <Input placeholder="例如：校验订单落库数量" data-testid="wb-db-name-input" />
          </Form.Item>
          <Form.Item
            name="sql_template"
            label="SQL 模板（仅支持 SELECT，可用 {{var}} 参数绑定）"
            rules={[{ required: true, message: '请输入 SQL 模板' }]}
          >
            <Input.TextArea
              rows={3}
              placeholder="SELECT COUNT(*) AS cnt FROM orders WHERE id = {{orderId}}"
              style={{ fontFamily: 'monospace' }}
              data-testid="wb-db-sql-input"
            />
          </Form.Item>
          <Space style={{ width: '100%' }} size="middle" align="start">
            <Form.Item name="operator" label="操作符" style={{ width: 210 }}>
              <Select options={DB_OPERATORS} />
            </Form.Item>
            <Form.Item
              name="field"
              label="字段名（count 可留空）"
              style={{ flex: 1, minWidth: 180 }}
            >
              <Input placeholder="如 id（取首行该字段值）" />
            </Form.Item>
          </Space>
          <Form.Item name="value" label="预期值">
            <Input placeholder="例如 1（纯数字会自动按数值比对）" data-testid="wb-db-value-input" />
          </Form.Item>
          <Form.Item name="is_active" label="启用" valuePropName="checked">
            <Switch />
          </Form.Item>

          {editingDb && (
            <div style={{ padding: 12, background: '#f8fafc', borderRadius: 6, border: '1px solid #e2e8f0' }}>
              <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 8 }}>试跑断言</div>
              <Space wrap>
                <Select
                  size="small"
                  style={{ width: 240 }}
                  placeholder="选择测试环境"
                  value={modalTestEnvId || undefined}
                  onChange={setModalTestEnvId}
                  showSearch
                  optionFilterProp="label"
                  options={environments.map((e) => ({ value: e.id, label: e.name }))}
                />
                <Button
                  size="small"
                  icon={<ExperimentOutlined />}
                  loading={modalTesting}
                  onClick={() => void handleModalTestDb()}
                  data-testid="wb-db-modal-test-btn"
                >
                  执行试跑
                </Button>
              </Space>
              {modalTestResult && (
                <Alert
                  style={{ marginTop: 10 }}
                  type={modalTestResult.passed ? 'success' : 'error'}
                  showIcon
                  title={modalTestResult.passed ? '断言通过' : '断言未通过'}
                  description={
                    <div style={{ fontSize: 12 }}>
                      {modalTestResult.sql && (
                        <div>
                          SQL：<code>{modalTestResult.sql}</code>
                        </div>
                      )}
                      <div>实际值：{JSON.stringify(modalTestResult.actual)}</div>
                      {modalTestResult.message && <div>说明：{modalTestResult.message}</div>}
                    </div>
                  }
                />
              )}
            </div>
          )}
        </Form>
      </Modal>
    </div>
  );
}
