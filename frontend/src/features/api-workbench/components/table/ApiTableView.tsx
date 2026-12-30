import { useMemo, useState } from 'react';
import {
  Button,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
  message,
} from 'antd';
import {
  CopyOutlined,
  DeleteOutlined,
  DownloadOutlined,
  ExperimentOutlined,
  FolderOutlined,
  PlayCircleOutlined,
  SearchOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { testCaseApi } from '../../../../services/api';
import { buildGroupSelectOptions, isUnderGroup } from '../../../../utils/apiModules';
import type { Project, TestCase } from '../../../../types';
import {
  workbenchQueryKeys,
  type LatestCaseStatus,
} from '../../hooks/useApiTreeQuery';
import { resolveCaseStatus, STATUS_META } from '../../utils/caseStatus';
import { METHOD_TEXT_COLOR } from '../tabs/RequestTabBar';

export interface ApiTableViewProps {
  projectId?: string | null;
  projects: Project[];
  cases: TestCase[];
  statuses: Record<string, LatestCaseStatus>;
  allGroupPaths: string[];
  loading: boolean;
  statusFilter: string | null;
  groupFilter: string;
  onGroupFilterChange: (group: string) => void;
  onOpenCase: (tc: TestCase) => void;
  onBatchExecuteSelected: (caseIds: string[]) => void;
  onBatchGenerateSelected?: (caseIds: string[]) => void;
}

const METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'];

export default function ApiTableView({
  projectId,
  projects,
  cases,
  statuses,
  allGroupPaths,
  loading,
  statusFilter,
  groupFilter,
  onGroupFilterChange,
  onOpenCase,
  onBatchExecuteSelected,
  onBatchGenerateSelected,
}: ApiTableViewProps) {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState('');
  const [methodFilter, setMethodFilter] = useState<string>('');
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [moveOpen, setMoveOpen] = useState(false);
  const [targetProjectId, setTargetProjectId] = useState<string>('__keep__');
  const [targetGroupPath, setTargetGroupPath] = useState<string>('');

  const filtered = useMemo(() => {
    const kw = search.trim().toLowerCase();
    return cases.filter((tc) => {
      if (methodFilter && tc.method?.toUpperCase() !== methodFilter) return false;
      if (groupFilter !== '__all__') {
        if (groupFilter === '' && (tc.group_path || '').trim()) return false;
        if (groupFilter !== '' && !isUnderGroup(tc.group_path, groupFilter)) return false;
      }
      if (statusFilter) {
        const s = resolveCaseStatus(tc.color_tag, statuses[tc.id]?.status);
        if (s !== statusFilter) return false;
      }
      if (kw) {
        const hay = `${tc.title} ${tc.url} ${tc.group_path || ''}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [cases, groupFilter, methodFilter, search, statusFilter, statuses]);

  const groupOptions = useMemo(
    () => [
      { value: '__all__', label: '全部分组' },
      ...buildGroupSelectOptions(allGroupPaths, {
        includeEmpty: true,
        emptyLabel: '未分组',
      }).map((o) => ({ value: o.value, label: o.display })),
    ],
    [allGroupPaths]
  );

  const moveGroupOptions = useMemo(
    () =>
      buildGroupSelectOptions(allGroupPaths, {
        includeEmpty: true,
        emptyLabel: '未分组（移除分组）',
      }).map((o) => ({ value: o.value, label: o.display })),
    [allGroupPaths]
  );

  const refresh = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.cases(projectId) }),
      queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.groups(projectId) }),
      queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.statuses(projectId) }),
    ]);
  };

  async function handleBatchMove() {
    const destProjectId =
      targetProjectId === '__keep__'
        ? projectId ?? null
        : targetProjectId === '__none__'
          ? null
          : targetProjectId;
    try {
      await testCaseApi.batchMove(
        selectedIds,
        destProjectId,
        targetGroupPath || null
      );
      message.success(`已移动 ${selectedIds.length} 条接口`);
      setMoveOpen(false);
      setSelectedIds([]);
      await refresh();
    } catch (err: any) {
      message.error(err?.message || '批量移动失败');
    }
  }

  async function handleBatchDelete() {
    try {
      await testCaseApi.batchDelete(selectedIds);
      message.success(`已删除 ${selectedIds.length} 条接口`);
      setSelectedIds([]);
      await refresh();
    } catch (err: any) {
      message.error(err?.message || '批量删除失败');
    }
  }

  return (
    <div className="wb-table-view" data-testid="wb-table-view">
      <div className="wb-table-toolbar">
        <Space size={8} wrap>
          <Input
            size="small"
            allowClear
            prefix={<SearchOutlined style={{ color: '#94a3b8' }} />}
            placeholder="搜索名称 / URL / 分组"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{ width: 240 }}
          />
          <Select
            size="small"
            value={methodFilter}
            onChange={setMethodFilter}
            style={{ width: 112 }}
            options={[
              { value: '', label: '全部方法' },
              ...METHODS.map((m) => ({ value: m, label: m })),
            ]}
          />
          <Select
            size="small"
            showSearch
            optionFilterProp="label"
            value={groupFilter}
            onChange={onGroupFilterChange}
            style={{ width: 190 }}
            options={groupOptions}
          />
          <span style={{ fontSize: 12, color: '#64748b' }}>
            共 {filtered.length} 条
          </span>
        </Space>

        {selectedIds.length > 0 && (
          <Space size={6} wrap>
            <Tag color="geekblue" style={{ margin: 0 }}>
              已选 {selectedIds.length} 条
            </Tag>
            <Button
              size="small"
              type="primary"
              icon={<ThunderboltOutlined />}
              onClick={() => onBatchExecuteSelected(selectedIds)}
            >
              批量执行
            </Button>
            {onBatchGenerateSelected && (
              <Button
                size="small"
                icon={<ExperimentOutlined />}
                onClick={() => onBatchGenerateSelected(selectedIds)}
              >
                批量生成用例
              </Button>
            )}
            <Button
              size="small"
              icon={<FolderOutlined />}
              onClick={() => {
                setTargetProjectId('__keep__');
                setTargetGroupPath('');
                setMoveOpen(true);
              }}
            >
              移动（跨项目/分组）
            </Button>
            <Popconfirm
              title={`确认删除选中的 ${selectedIds.length} 条接口？`}
              onConfirm={() => void handleBatchDelete()}
            >
              <Button size="small" danger icon={<DeleteOutlined />}>
                批量删除
              </Button>
            </Popconfirm>
            <Button size="small" onClick={() => setSelectedIds([])}>
              取消选择
            </Button>
          </Space>
        )}
      </div>

      <div style={{ flex: 1, minHeight: 0, overflow: 'auto', padding: '0 12px 12px' }}>
        <Table
          size="small"
          loading={loading}
          rowKey={(r) => r.id}
          dataSource={filtered}
          pagination={{ pageSize: 20, showSizeChanger: true }}
          rowSelection={{
            selectedRowKeys: selectedIds,
            onChange: (keys) => setSelectedIds(keys.map(String)),
          }}
          columns={[
            {
              title: '方法',
              dataIndex: 'method',
              width: 78,
              render: (m: string) => (
                <span
                  style={{
                    fontWeight: 700,
                    fontSize: 12,
                    color: METHOD_TEXT_COLOR[m?.toUpperCase()] || '#475569',
                  }}
                >
                  {m}
                </span>
              ),
            },
            {
              title: '接口名称',
              dataIndex: 'title',
              width: 220,
              ellipsis: true,
              render: (title: string, record: TestCase) => (
                <Button
                  type="link"
                  size="small"
                  style={{ padding: 0, fontWeight: 500 }}
                  onClick={() => onOpenCase(record)}
                >
                  {title}
                </Button>
              ),
            },
            {
              title: 'URL',
              dataIndex: 'url',
              ellipsis: true,
              render: (url: string) => <code style={{ fontSize: 12 }}>{url}</code>,
            },
            {
              title: '分组',
              dataIndex: 'group_path',
              width: 170,
              ellipsis: true,
              render: (v: string) => v || '未分组',
            },
            {
              title: '状态',
              width: 90,
              render: (_: unknown, r: TestCase) => {
                const s = resolveCaseStatus(r.color_tag, statuses[r.id]?.status);
                const meta = STATUS_META[s] || STATUS_META.none;
                return (
                  <Tag color={meta.tagColor} style={{ margin: 0 }}>
                    {meta.label}
                  </Tag>
                );
              },
            },
            {
              title: '耗时',
              width: 84,
              render: (_: unknown, r: TestCase) => {
                const d = statuses[r.id]?.duration;
                return typeof d === 'number' && d > 0 ? `${d.toFixed(2)}s` : '-';
              },
            },
            {
              title: '操作',
              width: 168,
              render: (_: unknown, record: TestCase) => (
                <Space size={2}>
                  <Tooltip title="打开调试">
                    <Button
                      size="small"
                      type="text"
                      icon={<PlayCircleOutlined />}
                      onClick={() => onOpenCase(record)}
                    />
                  </Tooltip>
                  <Tooltip title="复制接口">
                    <Button
                      size="small"
                      type="text"
                      icon={<CopyOutlined />}
                      onClick={async () => {
                        await testCaseApi.copy(record.id);
                        message.success('已复制');
                        await refresh();
                      }}
                    />
                  </Tooltip>
                  <Tooltip title="下载 Markdown 文档">
                    <Button
                      size="small"
                      type="text"
                      icon={<DownloadOutlined />}
                      onClick={async () => {
                        try {
                          await testCaseApi.downloadDoc(record.id);
                        } catch (err: any) {
                          message.error(err?.message || '下载失败');
                        }
                      }}
                    />
                  </Tooltip>
                  <Popconfirm
                    title={`删除接口「${record.title}」？`}
                    onConfirm={async () => {
                      await testCaseApi.delete(record.id);
                      message.success('已删除');
                      await refresh();
                    }}
                  >
                    <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                  </Popconfirm>
                </Space>
              ),
            },
          ]}
        />
      </div>

      <Modal
        title={`批量移动 ${selectedIds.length} 条接口`}
        open={moveOpen}
        onCancel={() => setMoveOpen(false)}
        onOk={() => void handleBatchMove()}
        okText="确定移动"
        cancelText="取消"
        destroyOnHidden
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <div>
            <div style={{ fontSize: 12, color: '#64748b', marginBottom: 4 }}>
              目标项目
            </div>
            <Select
              style={{ width: '100%' }}
              value={targetProjectId}
              onChange={setTargetProjectId}
              options={[
                { value: '__keep__', label: '保持原项目' },
                { value: '__none__', label: '移出项目（变为未分类）' },
                ...projects.map((p) => ({ value: p.id, label: p.name })),
              ]}
            />
          </div>
          <div>
            <div style={{ fontSize: 12, color: '#64748b', marginBottom: 4 }}>
              目标分组
            </div>
            <Select
              style={{ width: '100%' }}
              showSearch
              optionFilterProp="label"
              value={targetGroupPath}
              onChange={setTargetGroupPath}
              options={moveGroupOptions}
            />
          </div>
        </Space>
      </Modal>
    </div>
  );
}
