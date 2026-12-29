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
  Table,
  Tag,
  message,
} from 'antd';
import {
  DatabaseOutlined,
  DeleteOutlined,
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
import type { AssertionDraftRow } from '../../store/types';
import { createAssertionDraftRow } from '../../utils/draftMapper';
import { workbenchQueryKeys } from '../../hooks/useApiTreeQuery';

export interface AssertionsPanelProps {
  caseId?: string;
  environmentId?: string | null;
  assertions: AssertionDraftRow[];
  onChange: (assertions: AssertionDraftRow[]) => void;
}

const TEMPLATES = [
  { label: '状态码 = 200', type: 'status_code', expression: '', operator: 'eq', expected_text: '200' },
  { label: '业务状态成功', type: 'business_status', expression: '', operator: 'eq', expected_text: 'passed' },
  { label: '$.code = 0', type: 'json_path', expression: '$.code', operator: 'eq', expected_text: '0' },
  { label: '耗时 ≤ 1s', type: 'response_time', expression: '', operator: 'le', expected_text: '1.0' },
];

export default function AssertionsPanel({
  caseId,
  environmentId,
  assertions,
  onChange,
}: AssertionsPanelProps) {
  const queryClient = useQueryClient();
  const [dbModalOpen, setDbModalOpen] = useState(false);
  const [dbForm] = Form.useForm();
  const [testingDbId, setTestingDbId] = useState<string | null>(null);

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

  async function handleCreateDbAssertion() {
    if (!caseId) return;
    try {
      const values = await dbForm.validateFields();
      await dbAssertionApi.create({
        test_case_id: caseId,
        name: values.name,
        sql: values.sql,
        expected: values.expected,
        operator: values.operator || 'eq',
      });
      message.success('已添加数据库断言');
      setDbModalOpen(false);
      await queryClient.invalidateQueries({
        queryKey: workbenchQueryKeys.dbAssertions(caseId),
      });
    } catch (err: any) {
      if (err?.errorFields) return;
      message.error(err?.message || '添加数据库断言失败');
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
        message.error(res.data?.message || 'DB 断言未通过');
      }
    } catch (err: any) {
      message.error(err?.message || '执行 DB 断言失败');
    } finally {
      setTestingDbId(null);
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
              onClick={() => {
                dbForm.resetFields();
                dbForm.setFieldsValue({ operator: 'eq' });
                setDbModalOpen(true);
              }}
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
                { title: '名称', dataIndex: 'name', width: 150, ellipsis: true },
                {
                  title: 'SQL',
                  dataIndex: 'sql',
                  ellipsis: true,
                  render: (val: string) => <code style={{ fontSize: 12 }}>{val}</code>,
                },
                {
                  title: '校验',
                  width: 120,
                  render: (_: any, r: any) => (
                    <Tag style={{ margin: 0 }}>
                      {r.operator} {String(r.expected ?? '')}
                    </Tag>
                  ),
                },
                {
                  title: '操作',
                  width: 100,
                  render: (_: any, r: any) => (
                    <Space size={4}>
                      <Button
                        type="link"
                        size="small"
                        icon={<PlayCircleOutlined />}
                        loading={testingDbId === r.id}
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
        title="新建数据库断言"
        open={dbModalOpen}
        onCancel={() => setDbModalOpen(false)}
        onOk={() => void handleCreateDbAssertion()}
        okText="保存"
        cancelText="取消"
        destroyOnHidden
      >
        <Form form={dbForm} layout="vertical">
          <Form.Item name="name" label="断言名称" rules={[{ required: true }]}>
            <Input placeholder="例如：校验订单落库数量" />
          </Form.Item>
          <Form.Item name="sql" label="SQL 查询" rules={[{ required: true }]}>
            <Input.TextArea rows={3} placeholder="SELECT COUNT(*) FROM orders WHERE ..." />
          </Form.Item>
          <Form.Item name="operator" label="操作符">
            <Select options={ASSERTION_OPERATORS} />
          </Form.Item>
          <Form.Item name="expected" label="期望值" rules={[{ required: true }]}>
            <Input placeholder="1" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
