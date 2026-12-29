import { useState } from 'react';
import {
  Button,
  Empty,
  Space,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  ExperimentOutlined,
  PlayCircleOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  aiApi,
  apiCaseRecordApi,
  type ApiCaseRecord,
} from '../../../../services/api';
import type { RequestDraft } from '../../store/types';
import { METHOD_TEXT_COLOR } from '../tabs/RequestTabBar';

export interface ApiLinkedCasesViewProps {
  projectId?: string | null;
  draft: RequestDraft;
  onLoadToDebug: (record: ApiCaseRecord) => void;
}

const CASE_TYPE_LABEL: Record<string, string> = {
  normal: '正常',
  exception: '异常',
  boundary: '边界',
  permission: '权限',
};

export default function ApiLinkedCasesView({
  projectId,
  draft,
  onLoadToDebug,
}: ApiLinkedCasesViewProps) {
  const queryClient = useQueryClient();
  const [generating, setGenerating] = useState(false);

  const keyword = (draft.url || '').split('?')[0].replace(/\{\{[^}]+\}\}/g, '').trim();
  const queryKey = ['api-workbench', 'linked-cases', projectId ?? '__all__', keyword];

  const casesQuery = useQuery({
    queryKey,
    queryFn: async () => {
      const res = await apiCaseRecordApi.list({
        page: 1,
        page_size: 100,
        project_id: projectId || undefined,
        keyword: keyword || draft.title || undefined,
      });
      return res.data ?? [];
    },
  });

  async function handleAiGenerate() {
    setGenerating(true);
    try {
      let parsedBody: unknown = undefined;
      if (draft.bodyMode === 'raw' && draft.body.trim()) {
        try {
          parsedBody = JSON.parse(draft.body);
        } catch {
          parsedBody = draft.body;
        }
      }
      const res = await aiApi.generateTestCases({
        source_type: 'interface',
        source_data: {
          name: draft.title,
          title: draft.title,
          method: draft.method,
          url: draft.url,
          headers: Object.fromEntries(
            draft.headers.filter((h) => h.enabled && h.key.trim()).map((h) => [h.key, h.value])
          ),
          params: Object.fromEntries(
            draft.params.filter((p) => p.enabled && p.key.trim()).map((p) => [p.key, p.value])
          ),
          body: parsedBody,
        },
      });
      const generated = res.data?.cases ?? [];
      if (generated.length === 0) {
        message.info('AI 未返回新的测试用例');
        return;
      }
      await apiCaseRecordApi.bulkImport({
        cases: generated,
        project_id: projectId || null,
        interface_name: draft.title,
        group_path: draft.group_path || null,
      });
      message.success(`已生成并导入 ${generated.length} 条关联用例`);
      await queryClient.invalidateQueries({ queryKey });
    } catch (err: any) {
      message.error(err?.message || 'AI 生成用例失败');
    } finally {
      setGenerating(false);
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }} data-testid="wb-cases-view">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
        <Typography.Title level={5} style={{ margin: 0 }}>
          关联测试用例 ({casesQuery.data?.length ?? 0})
        </Typography.Title>
        <Space size={8}>
          <Button
            size="small"
            icon={<ReloadOutlined />}
            onClick={() => void casesQuery.refetch()}
          >
            刷新
          </Button>
          <Button
            size="small"
            type="primary"
            icon={<ExperimentOutlined />}
            loading={generating}
            onClick={() => void handleAiGenerate()}
          >
            AI 生成并关联用例
          </Button>
        </Space>
      </div>

      <Table
        size="small"
        loading={casesQuery.isLoading}
        rowKey={(r) => r.id}
        dataSource={casesQuery.data ?? []}
        locale={{
          emptyText: (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description="暂无匹配该接口的用例记录，可点击右上角「AI 生成并关联用例」"
            />
          ),
        }}
        columns={[
          {
            title: '用例名称',
            dataIndex: 'title',
            ellipsis: true,
          },
          {
            title: '方法',
            dataIndex: 'method',
            width: 80,
            render: (m: string) => (
              <span style={{ fontWeight: 700, color: METHOD_TEXT_COLOR[m?.toUpperCase()] || '#334155' }}>
                {m}
              </span>
            ),
          },
          {
            title: '场景',
            dataIndex: 'case_type',
            width: 80,
            render: (t: string) => <Tag style={{ margin: 0 }}>{CASE_TYPE_LABEL[t] || t}</Tag>,
          },
          {
            title: '优先级',
            dataIndex: 'priority',
            width: 72,
          },
          {
            title: '操作',
            width: 130,
            render: (_: unknown, record: ApiCaseRecord) => (
              <Button
                size="small"
                type="link"
                icon={<PlayCircleOutlined />}
                onClick={() => onLoadToDebug(record)}
              >
                载入调试
              </Button>
            ),
          },
        ]}
      />
    </div>
  );
}
