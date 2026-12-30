import { useState } from 'react';
import {
  Button,
  Empty,
  InputNumber,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  DeleteOutlined,
  ExperimentOutlined,
  PlayCircleOutlined,
  ReloadOutlined,
  UnorderedListOutlined,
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
  onOpenCaseLibrary?: () => void;
  onCasesChanged?: () => void;
}

const CASE_TYPE_LABEL: Record<string, string> = {
  normal: '正常',
  exception: '异常',
  boundary: '边界',
  permission: '权限',
};

const CASE_TYPE_OPTIONS = Object.entries(CASE_TYPE_LABEL).map(([value, label]) => ({
  value,
  label,
}));

const STORAGE_MAX_CASES_KEY = 'wb-ai-max-cases';

function readSavedMaxCases(): number {
  try {
    const raw = Number(window.localStorage.getItem(STORAGE_MAX_CASES_KEY));
    if (Number.isFinite(raw) && raw >= 1 && raw <= 50) return Math.floor(raw);
  } catch {
    // 忽略 localStorage 不可用环境
  }
  return 10;
}

export default function ApiLinkedCasesView({
  projectId,
  draft,
  onLoadToDebug,
  onOpenCaseLibrary,
  onCasesChanged,
}: ApiLinkedCasesViewProps) {
  const queryClient = useQueryClient();
  const [generating, setGenerating] = useState(false);
  const [maxCases, setMaxCases] = useState<number>(readSavedMaxCases);
  const [caseTypes, setCaseTypes] = useState<string[]>([
    'normal',
    'exception',
    'boundary',
  ]);

  const rawPath = (draft.url || '').split('?')[0].replace(/\{\{[^}]+\}\}/g, '').trim();
  const normalizedUrl = rawPath && rawPath !== '/' ? rawPath : '';
  const interfaceName = (draft.title || '').trim();
  const queryKey = [
    'api-workbench',
    'linked-cases',
    projectId ?? '__all__',
    interfaceName,
    normalizedUrl,
  ];

  const casesQuery = useQuery({
    queryKey,
    enabled: Boolean(interfaceName || normalizedUrl),
    queryFn: async () => {
      const res = await apiCaseRecordApi.list({
        page: 1,
        page_size: 100,
        project_id: projectId || undefined,
        interface_name: interfaceName || undefined,
        interface_url: normalizedUrl || undefined,
      });
      return res.data ?? [];
    },
  });

  function handleMaxCasesChange(value: number | null) {
    const next = typeof value === 'number' && value >= 1 ? Math.min(50, Math.floor(value)) : 10;
    setMaxCases(next);
    try {
      window.localStorage.setItem(STORAGE_MAX_CASES_KEY, String(next));
    } catch {
      // ignore
    }
  }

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
        options: {
          max_cases: maxCases,
          case_types: caseTypes.length > 0 ? caseTypes : undefined,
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
      await queryClient.invalidateQueries({ queryKey: ['api-workbench', 'linked-cases'] });
      onCasesChanged?.();
    } catch (err: any) {
      message.error(err?.message || 'AI 生成用例失败');
    } finally {
      setGenerating(false);
    }
  }

  async function handleDelete(recordId: string) {
    try {
      await apiCaseRecordApi.remove(recordId);
      message.success('用例已删除');
      await queryClient.invalidateQueries({ queryKey: ['api-workbench', 'linked-cases'] });
      onCasesChanged?.();
    } catch (err: any) {
      message.error(err?.message || '删除用例失败');
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }} data-testid="wb-cases-view">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
        <Typography.Title level={5} style={{ margin: 0 }}>
          关联测试用例 ({casesQuery.data?.length ?? 0})
        </Typography.Title>
        <Space size={8} wrap>
          <Space size={4}>
            <span style={{ fontSize: 13, color: '#56606b' }}>条数</span>
            <InputNumber
              size="small"
              min={1}
              max={50}
              value={maxCases}
              onChange={handleMaxCasesChange}
              style={{ width: 64 }}
              aria-label="生成用例条数"
            />
          </Space>
          <Select
            size="small"
            mode="multiple"
            maxTagCount="responsive"
            placeholder="场景"
            value={caseTypes}
            onChange={setCaseTypes}
            options={CASE_TYPE_OPTIONS}
            style={{ minWidth: 150 }}
            aria-label="生成用例场景"
          />
          {onOpenCaseLibrary && (
            <Button
              size="small"
              icon={<UnorderedListOutlined />}
              onClick={onOpenCaseLibrary}
            >
              用例库管理
            </Button>
          )}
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
            width: 170,
            render: (_: unknown, record: ApiCaseRecord) => (
              <Space size={0}>
                <Button
                  size="small"
                  type="link"
                  icon={<PlayCircleOutlined />}
                  onClick={() => onLoadToDebug(record)}
                >
                  载入调试
                </Button>
                <Popconfirm
                  title="确认删除该用例？"
                  onConfirm={() => void handleDelete(record.id)}
                >
                  <Button
                    size="small"
                    type="link"
                    danger
                    icon={<DeleteOutlined />}
                  >
                    删除
                  </Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />
    </div>
  );
}
