import { Button, Descriptions, Empty, Space, Table, Tag, Typography, message } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import { testCaseApi } from '../../../../services/api';
import type { RequestDraft } from '../../store/types';
import { METHOD_TEXT_COLOR } from '../tabs/RequestTabBar';

export interface ApiDocViewProps {
  caseId: string;
  draft: RequestDraft;
}

export default function ApiDocView({ caseId, draft }: ApiDocViewProps) {
  const method = draft.method.toUpperCase();

  async function handleDownloadDoc() {
    try {
      await testCaseApi.downloadDoc(caseId);
      message.success('已开始下载接口文档');
    } catch (err: any) {
      message.error(err?.message || '下载文档失败');
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16, maxWidth: 920 }} data-testid="wb-doc-view">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12 }}>
        <div>
          <Typography.Title level={4} style={{ margin: 0 }}>
            {draft.title}
          </Typography.Title>
          <Space size={8} style={{ marginTop: 8 }}>
            <Tag style={{ margin: 0, fontWeight: 700, color: METHOD_TEXT_COLOR[method] || '#334155' }}>
              {method}
            </Tag>
            <code style={{ fontSize: 13 }}>{draft.url || '(未填写 URL)'}</code>
          </Space>
        </div>
        <Button icon={<DownloadOutlined />} onClick={() => void handleDownloadDoc()}>
          下载 Markdown 文档
        </Button>
      </div>

      <Descriptions size="small" column={2} bordered>
        <Descriptions.Item label="所属分组">
          {draft.group_path || '未分组'}
        </Descriptions.Item>
        <Descriptions.Item label="超时 / 重试">
          {draft.timeout}s / 重试 {draft.retryCount} 次
        </Descriptions.Item>
        <Descriptions.Item label="标签" span={2}>
          {draft.markers.length > 0 ? (
            <Space size={4} wrap>
              {draft.markers.map((m) => (
                <Tag key={m}>{m}</Tag>
              ))}
            </Space>
          ) : (
            '-'
          )}
        </Descriptions.Item>
        <Descriptions.Item label="接口说明" span={2}>
          <div style={{ whiteSpace: 'pre-wrap' }}>{draft.description || '暂无说明'}</div>
        </Descriptions.Item>
      </Descriptions>

      <div>
        <Typography.Title level={5} style={{ marginBottom: 8 }}>
          Query 参数 ({draft.params.filter((p) => p.enabled && p.key.trim()).length})
        </Typography.Title>
        <Table
          size="small"
          pagination={false}
          rowKey={(r) => r.id}
          locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无 Query 参数" /> }}
          dataSource={draft.params.filter((p) => p.enabled && p.key.trim())}
          columns={[
            { title: '参数名', dataIndex: 'key', width: 200 },
            { title: '示例值', dataIndex: 'value' },
            { title: '备注', dataIndex: 'description', render: (v: string) => v || '-' },
          ]}
        />
      </div>

      <div>
        <Typography.Title level={5} style={{ marginBottom: 8 }}>
          请求头 ({draft.headers.filter((h) => h.enabled && h.key.trim()).length})
        </Typography.Title>
        <Table
          size="small"
          pagination={false}
          rowKey={(r) => r.id}
          locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无自定义请求头" /> }}
          dataSource={draft.headers.filter((h) => h.enabled && h.key.trim())}
          columns={[
            { title: 'Header', dataIndex: 'key', width: 220 },
            { title: '值', dataIndex: 'value' },
            { title: '备注', dataIndex: 'description', render: (v: string) => v || '-' },
          ]}
        />
      </div>

      <div>
        <Typography.Title level={5} style={{ marginBottom: 8 }}>
          请求体 ({draft.bodyMode})
        </Typography.Title>
        {draft.bodyMode === 'none' ? (
          <div style={{ color: '#94a3b8', fontSize: 13 }}>无请求体</div>
        ) : (
          <pre
            style={{
              background: '#0f172a',
              color: '#e2e8f0',
              padding: 12,
              borderRadius: 6,
              fontSize: 12.5,
              overflow: 'auto',
              margin: 0,
            }}
          >
            {draft.bodyMode === 'raw'
              ? draft.body || '(空)'
              : draft.bodyMode === 'graphql'
                ? `${draft.graphqlQuery}\n\nVariables:\n${draft.graphqlVariables}`
                : draft.bodyMode === 'x-www-form-urlencoded'
                  ? draft.formBody
                  : JSON.stringify(
                      draft.formFiles.map((f) => ({
                        key: f.key,
                        type: f.fieldType,
                        value: f.fieldType === 'file' ? f.file?.name || f.savedFile?.filename : f.value,
                      })),
                      null,
                      2
                    )}
          </pre>
        )}
      </div>

      <div>
        <Typography.Title level={5} style={{ marginBottom: 8 }}>
          断言规则 ({draft.assertions.length})
        </Typography.Title>
        <Table
          size="small"
          pagination={false}
          rowKey={(r) => r.id}
          locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无断言（执行时自动检查业务状态）" /> }}
          dataSource={draft.assertions}
          columns={[
            { title: '类型', dataIndex: 'assertion_type', width: 130 },
            { title: '表达式', dataIndex: 'expression', render: (v: string) => v || '-' },
            { title: '操作符', dataIndex: 'operator', width: 90 },
            { title: '期望值', dataIndex: 'expected_text' },
            { title: '优先级', dataIndex: 'priority', width: 80 },
          ]}
        />
      </div>
    </div>
  );
}
