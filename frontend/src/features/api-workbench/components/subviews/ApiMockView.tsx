import { useState } from 'react';
import {
  Button,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import { DeleteOutlined, PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { mockApi, type ExecutionResultData } from '../../../../services/api';
import { renderResponseBody } from '../../../../utils/httpResponse';
import type { RequestDraft } from '../../store/types';

export interface ApiMockViewProps {
  projectId?: string | null;
  draft: RequestDraft;
  lastResult: ExecutionResultData | null;
}

function extractMockPath(rawUrl: string): string {
  try {
    if (/^https?:\/\//i.test(rawUrl)) return new URL(rawUrl).pathname;
  } catch {
    // ignore
  }
  return (rawUrl || '').split('?')[0].replace(/\{\{[^}]+\}\}/g, '').trim() || '/mock';
}

export default function ApiMockView({
  projectId,
  draft,
  lastResult,
}: ApiMockViewProps) {
  const queryClient = useQueryClient();
  const [modalOpen, setModalOpen] = useState(false);
  const [form] = Form.useForm();
  const mockPath = extractMockPath(draft.url);
  const method = draft.method.toUpperCase();
  const queryKey = ['api-workbench', 'mocks', projectId ?? '__all__', mockPath, method];

  const mocksQuery = useQuery({
    queryKey,
    queryFn: async () => {
      const pageSize = 100;
      const all: any[] = [];
      for (let page = 1; page <= 5; page += 1) {
        const res = await mockApi.list({ page, page_size: pageSize });
        const batch = Array.isArray(res.data) ? res.data : [];
        all.push(...batch);
        const total = typeof res.total === 'number' ? res.total : all.length;
        if (batch.length < pageSize || all.length >= total) {
          break;
        }
      }
      return all.filter((item: any) => {
        const p = String(item.path || '').replace(/^\/+|\/+$/g, '');
        const target = mockPath.replace(/^\/+|\/+$/g, '');
        return !target || p === target || p.includes(target) || target.includes(p);
      });
    },
  });

  function openCreateModal(useLastResponse: boolean) {
    form.resetFields();
    const resBody =
      useLastResponse && lastResult?.response
        ? renderResponseBody(lastResult.response.body, lastResult.response.text)
        : '{\n  "code": 0,\n  "data": {}\n}';
    form.setFieldsValue({
      name: `${draft.title || '接口'} Mock`,
      path: mockPath,
      status_code: useLastResponse ? (lastResult?.response?.status_code ?? 200) : 200,
      delay_ms: 0,
      response_body: resBody,
    });
    setModalOpen(true);
  }

  async function handleSave() {
    try {
      const values = await form.validateFields();
      await mockApi.create({
        name: values.name,
        method,
        path: values.path,
        status_code: values.status_code,
        delay_ms: values.delay_ms || 0,
        response_headers: JSON.stringify({ 'Content-Type': 'application/json' }),
        response_body: values.response_body || '{}',
        is_enabled: true,
        project_id: projectId || null,
      });
      message.success('Mock 规则已创建');
      setModalOpen(false);
      await queryClient.invalidateQueries({ queryKey });
    } catch (err: any) {
      if (err?.errorFields) return;
      message.error(err?.message || '创建 Mock 失败');
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }} data-testid="wb-mock-view">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
        <Typography.Title level={5} style={{ margin: 0 }}>
          关联 Mock 规则 ({mocksQuery.data?.length ?? 0})
        </Typography.Title>
        <Space size={8}>
          <Button size="small" icon={<ReloadOutlined />} onClick={() => void mocksQuery.refetch()}>
            刷新
          </Button>
          {lastResult?.response && (
            <Button size="small" onClick={() => openCreateModal(true)}>
              用上次响应创建 Mock
            </Button>
          )}
          <Button
            size="small"
            type="primary"
            icon={<PlusOutlined />}
            onClick={() => openCreateModal(false)}
          >
            新建 Mock
          </Button>
        </Space>
      </div>

      <Table
        size="small"
        loading={mocksQuery.isLoading}
        rowKey={(r: any) => r.id}
        dataSource={mocksQuery.data ?? []}
        locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无匹配的 Mock 规则" /> }}
        columns={[
          { title: '名称', dataIndex: 'name', ellipsis: true },
          { title: '方法', dataIndex: 'method', width: 80, render: (m: string) => <Tag>{m}</Tag> },
          { title: '路径', dataIndex: 'path', ellipsis: true, render: (p: string) => <code>{p}</code> },
          { title: '状态码', dataIndex: 'status_code', width: 80 },
          {
            title: '启用',
            dataIndex: 'is_enabled',
            width: 80,
            render: (enabled: boolean, r: any) => (
              <Switch
                size="small"
                checked={enabled}
                onChange={async () => {
                  await mockApi.toggle(r.id);
                  await queryClient.invalidateQueries({ queryKey });
                }}
              />
            ),
          },
          {
            title: '操作',
            width: 80,
            render: (_: unknown, r: any) => (
              <Popconfirm
                title="删除该 Mock 规则？"
                onConfirm={async () => {
                  await mockApi.delete(r.id);
                  message.success('已删除');
                  await queryClient.invalidateQueries({ queryKey });
                }}
              >
                <Button type="text" size="small" danger icon={<DeleteOutlined />} />
              </Popconfirm>
            ),
          },
        ]}
      />

      <Modal
        title="新建 Mock 规则"
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={() => void handleSave()}
        okText="创建"
        cancelText="取消"
        destroyOnHidden
      >
        <Form form={form} layout="vertical">
          <Form.Item name="name" label="规则名称" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="path" label="匹配路径" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="status_code" label="响应状态码">
            <InputNumber min={100} max={599} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="delay_ms" label="延迟 (ms)">
            <InputNumber min={0} max={60000} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="response_body" label="响应 Body">
            <Input.TextArea rows={5} style={{ fontFamily: 'monospace' }} />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
