import { useMemo, useState } from 'react';
import {
  Button,
  Modal,
  Popconfirm,
  Progress,
  Select,
  Space,
  Table,
  Tag,
  message,
} from 'antd';
import {
  DeleteOutlined,
  ExperimentOutlined,
  EyeOutlined,
  FolderOutlined,
  PlayCircleOutlined,
} from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { testCaseApi, type ExecutionResultData } from '../../../../services/api';
import ExecutionResultView from '../../../../components/ExecutionResultView';
import { buildGroupSelectOptions } from '../../../../utils/apiModules';
import type { Project } from '../../../../types';
import { workbenchQueryKeys } from '../../hooks/useApiTreeQuery';
import { STATUS_META } from '../../utils/caseStatus';
import type { BatchExecuteResultPayload } from './BatchExecuteModal';

export interface BatchActionBarProps {
  projectId?: string | null;
  projects?: Project[];
  environmentId?: string | null;
  selectedCaseIds: string[];
  allGroupPaths: string[];
  onClearSelection: () => void;
  onBatchGenerate?: (caseIds: string[]) => void;
  externalBatchResult?: BatchExecuteResultPayload | null;
  onCloseExternalBatchResult?: () => void;
}

export default function BatchActionBar({
  projectId,
  projects = [],
  environmentId,
  selectedCaseIds,
  allGroupPaths,
  onClearSelection,
  onBatchGenerate,
  externalBatchResult,
  onCloseExternalBatchResult,
}: BatchActionBarProps) {
  const queryClient = useQueryClient();
  const [executing, setExecuting] = useState(false);
  const [moveOpen, setMoveOpen] = useState(false);
  const [targetProjectId, setTargetProjectId] = useState<string>('__keep__');
  const [targetGroup, setTargetGroup] = useState<string>('');
  const [localBatchResult, setLocalBatchResult] = useState<BatchExecuteResultPayload | null>(null);
  const [detailRow, setDetailRow] = useState<any | null>(null);

  const groupOptions = useMemo(
    () =>
      buildGroupSelectOptions(allGroupPaths, {
        includeEmpty: true,
        emptyLabel: '未分组（移除分组）',
      }).map((o) => ({ value: o.value, label: o.display })),
    [allGroupPaths]
  );

  const activeResult = externalBatchResult ?? localBatchResult;

  const refreshAll = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.cases(projectId) }),
      queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.groups(projectId) }),
      queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.statuses(projectId) }),
    ]);
  };

  async function handleBatchExecute() {
    if (selectedCaseIds.length === 0) return;
    setExecuting(true);
    try {
      const res = await testCaseApi.batchExecute(
        selectedCaseIds,
        environmentId || undefined
      );
      setLocalBatchResult(res.data);
      await refreshAll();
    } catch (err: any) {
      message.error(err?.message || '批量执行失败');
    } finally {
      setExecuting(false);
    }
  }

  async function handleBatchMove() {
    const destProjectId =
      targetProjectId === '__keep__'
        ? projectId ?? null
        : targetProjectId === '__none__'
          ? null
          : targetProjectId;
    try {
      await testCaseApi.batchMove(
        selectedCaseIds,
        destProjectId,
        targetGroup || null
      );
      message.success(`已移动 ${selectedCaseIds.length} 条接口`);
      setMoveOpen(false);
      onClearSelection();
      await refreshAll();
    } catch (err: any) {
      message.error(err?.message || '批量移动失败');
    }
  }

  async function handleBatchDelete() {
    try {
      await testCaseApi.batchDelete(selectedCaseIds);
      message.success(`已删除 ${selectedCaseIds.length} 条接口`);
      onClearSelection();
      await refreshAll();
    } catch (err: any) {
      message.error(err?.message || '批量删除失败');
    }
  }

  const toResultData = (row: any): ExecutionResultData => ({
    test_case_id: row.test_case_id || row.id || '',
    status: row.status || 'error',
    duration: typeof row.duration === 'number' ? row.duration : 0,
    request: row.request || { method: row.method || 'GET', url: row.url || '' },
    response: row.response ?? null,
    assertion_results: Array.isArray(row.assertion_results) ? row.assertion_results : [],
    extracted_variables: Array.isArray(row.extracted_variables) ? row.extracted_variables : [],
    error_message: row.error_message ?? null,
    executed_at: row.executed_at || new Date().toISOString(),
  });

  return (
    <>
      <div className="wb-batch-bar" data-testid="wb-batch-bar">
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
          <span style={{ fontWeight: 600, color: '#0f766e' }}>
            已选 {selectedCaseIds.length} 条接口
          </span>
          <Button
            type="link"
            size="small"
            style={{ padding: 0, height: 'auto' }}
            onClick={onClearSelection}
            disabled={selectedCaseIds.length === 0}
          >
            清空
          </Button>
        </div>
        <Space size={6} wrap>
          <Button
            size="small"
            type="primary"
            icon={<PlayCircleOutlined />}
            loading={executing}
            disabled={selectedCaseIds.length === 0}
            onClick={() => void handleBatchExecute()}
          >
            批量执行
          </Button>
          {onBatchGenerate && (
            <Button
              size="small"
              icon={<ExperimentOutlined />}
              disabled={selectedCaseIds.length === 0}
              onClick={() => onBatchGenerate(selectedCaseIds)}
            >
              批量生成用例
            </Button>
          )}
          <Button
            size="small"
            icon={<FolderOutlined />}
            disabled={selectedCaseIds.length === 0}
            onClick={() => {
              setTargetProjectId('__keep__');
              setTargetGroup('');
              setMoveOpen(true);
            }}
          >
            移动
          </Button>
          <Popconfirm
            title={`确认删除选中的 ${selectedCaseIds.length} 条接口？`}
            okText="删除"
            cancelText="取消"
            onConfirm={() => void handleBatchDelete()}
            disabled={selectedCaseIds.length === 0}
          >
            <Button
              size="small"
              danger
              icon={<DeleteOutlined />}
              disabled={selectedCaseIds.length === 0}
            >
              删除
            </Button>
          </Popconfirm>
        </Space>
      </div>

      <Modal
        title={`批量移动 ${selectedCaseIds.length} 条接口`}
        open={moveOpen}
        onCancel={() => setMoveOpen(false)}
        onOk={() => void handleBatchMove()}
        okText="确定移动"
        cancelText="取消"
        destroyOnHidden
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          {projects.length > 0 && (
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
          )}
          <div>
            <div style={{ fontSize: 12, color: '#64748b', marginBottom: 4 }}>
              目标分组
            </div>
            <Select
              style={{ width: '100%' }}
              showSearch
              optionFilterProp="label"
              value={targetGroup}
              onChange={setTargetGroup}
              options={groupOptions}
              placeholder="选择目标分组"
            />
          </div>
        </Space>
      </Modal>

      <Modal
        title="批量执行结果"
        open={Boolean(activeResult)}
        onCancel={() => {
          setLocalBatchResult(null);
          onCloseExternalBatchResult?.();
        }}
        footer={
          <Button
            type="primary"
            onClick={() => {
              setLocalBatchResult(null);
              onCloseExternalBatchResult?.();
            }}
          >
            关闭
          </Button>
        }
        width={740}
      >
        {activeResult && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <Space size={16} wrap>
              <Tag color="blue">总计 {activeResult.total}</Tag>
              <Tag color="green">通过 {activeResult.passed}</Tag>
              <Tag color="red">失败 {activeResult.failed}</Tag>
              <Tag color="orange">错误 {activeResult.error}</Tag>
            </Space>
            <Progress
              percent={
                activeResult.total > 0
                  ? Math.round((activeResult.passed / activeResult.total) * 100)
                  : 0
              }
              status={
                activeResult.failed > 0 || activeResult.error > 0
                  ? 'exception'
                  : 'success'
              }
            />
            <Table
              size="small"
              pagination={{ pageSize: 10 }}
              rowKey={(r: any, idx?: number) => r.test_case_id || String(idx)}
              dataSource={activeResult.results || []}
              columns={[
                { title: '接口', dataIndex: 'title', ellipsis: true },
                {
                  title: '状态',
                  dataIndex: 'status',
                  width: 84,
                  render: (val: string) => {
                    const meta = STATUS_META[val] || STATUS_META.none;
                    return (
                      <Tag color={meta.tagColor} style={{ margin: 0 }}>
                        {meta.label}
                      </Tag>
                    );
                  },
                },
                {
                  title: '耗时',
                  dataIndex: 'duration',
                  width: 84,
                  render: (val: number) =>
                    typeof val === 'number' ? `${val.toFixed(2)}s` : '-',
                },
                {
                  title: '说明',
                  dataIndex: 'error_message',
                  ellipsis: true,
                  render: (val: string) => val || '-',
                },
                {
                  title: '操作',
                  width: 78,
                  render: (_: unknown, record: any) => (
                    <Button
                      size="small"
                      type="link"
                      icon={<EyeOutlined />}
                      onClick={() => setDetailRow(record)}
                    >
                      详情
                    </Button>
                  ),
                },
              ]}
            />
          </div>
        )}
      </Modal>

      <Modal
        title={`执行详情 · ${detailRow?.title || ''}`}
        open={Boolean(detailRow)}
        onCancel={() => setDetailRow(null)}
        width={860}
        footer={
          <Button type="primary" onClick={() => setDetailRow(null)}>
            关闭
          </Button>
        }
        destroyOnHidden
      >
        {detailRow && <ExecutionResultView result={toResultData(detailRow)} />}
      </Modal>
    </>
  );
}
