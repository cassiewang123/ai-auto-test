import { useMemo, useState } from 'react';
import {
  Button,
  Modal,
  Progress,
  Segmented,
  Select,
  Space,
  Table,
  Tag,
  message,
} from 'antd';
import { EyeOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { testCaseApi, type ExecutionResultData } from '../../../../services/api';
import ExecutionResultView from '../../../../components/ExecutionResultView';
import { buildGroupSelectOptions, isUnderGroup } from '../../../../utils/apiModules';
import type { TestCase } from '../../../../types';
import {
  workbenchQueryKeys,
  type LatestCaseStatus,
} from '../../hooks/useApiTreeQuery';
import { resolveCaseStatus, STATUS_META } from '../../utils/caseStatus';
import { METHOD_TEXT_COLOR } from '../tabs/RequestTabBar';

export interface BatchExecuteResultPayload {
  total: number;
  passed: number;
  failed: number;
  error: number;
  results: any[];
}

export interface BatchExecuteModalProps {
  open: boolean;
  onClose: () => void;
  projectId?: string | null;
  environmentId?: string | null;
  cases: TestCase[];
  statuses: Record<string, LatestCaseStatus>;
  allGroupPaths: string[];
  initialSelectedIds?: string[];
  externalResult?: BatchExecuteResultPayload | null;
  onClearExternalResult?: () => void;
}

function toExecutionResultData(row: any): ExecutionResultData {
  return {
    test_case_id: row.test_case_id || row.id || '',
    status: row.status || 'error',
    duration: typeof row.duration === 'number' ? row.duration : 0,
    request: row.request || {
      method: row.method || 'GET',
      url: row.url || '',
      headers: {},
      params: {},
    },
    response: row.response ?? null,
    assertion_results: Array.isArray(row.assertion_results) ? row.assertion_results : [],
    extracted_variables: Array.isArray(row.extracted_variables) ? row.extracted_variables : [],
    error_message: row.error_message ?? null,
    executed_at: row.executed_at || new Date().toISOString(),
    pre_script_result: row.pre_script_result,
    post_script_result: row.post_script_result,
    retry_attempts: row.retry_attempts,
    session_cookies: row.session_cookies,
  };
}

export default function BatchExecuteModal({
  open,
  onClose,
  projectId,
  environmentId,
  cases,
  statuses,
  allGroupPaths,
  initialSelectedIds,
  externalResult,
  onClearExternalResult,
}: BatchExecuteModalProps) {
  const queryClient = useQueryClient();
  const [groupFilter, setGroupFilter] = useState<string>('__all__');
  const [selectionMode, setSelectionMode] = useState<'append' | 'replace'>('append');
  const [selectedIds, setSelectedIds] = useState<string[]>(initialSelectedIds ?? []);
  const [executing, setExecuting] = useState(false);
  const [localResult, setLocalResult] = useState<BatchExecuteResultPayload | null>(null);
  const [detailRow, setDetailRow] = useState<any | null>(null);

  const visibleCases = useMemo(() => {
    if (groupFilter === '__all__') return cases;
    if (groupFilter === '') return cases.filter((c) => !(c.group_path || '').trim());
    return cases.filter((c) => isUnderGroup(c.group_path, groupFilter));
  }, [cases, groupFilter]);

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

  const applyQuickSelect = (ids: string[]) => {
    if (selectionMode === 'replace') {
      setSelectedIds(ids);
    } else {
      setSelectedIds((prev) => Array.from(new Set([...prev, ...ids])));
    }
  };

  async function handleRun() {
    if (selectedIds.length === 0) return;
    setExecuting(true);
    try {
      const res = await testCaseApi.batchExecute(
        selectedIds,
        environmentId || undefined
      );
      setLocalResult(res.data);
      onClose();
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.cases(projectId) }),
        queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.statuses(projectId) }),
        queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.history(projectId) }),
      ]);
    } catch (err: any) {
      message.error(err?.message || '批量执行失败');
    } finally {
      setExecuting(false);
    }
  }

  const activeResult = externalResult ?? localResult;

  return (
    <>
      <Modal
        title="批量执行接口"
        open={open}
        onCancel={onClose}
        width={820}
        destroyOnHidden
        footer={[
          <Button key="cancel" onClick={onClose}>
            取消
          </Button>,
          <Button
            key="run"
            type="primary"
            icon={<ThunderboltOutlined />}
            loading={executing}
            disabled={selectedIds.length === 0}
            onClick={() => void handleRun()}
            data-testid="wb-batch-modal-run-btn"
          >
            执行 {selectedIds.length} 个接口
          </Button>,
        ]}
      >
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: 8,
            marginBottom: 12,
          }}
        >
          <Space size={8} wrap>
            <Select
              size="small"
              style={{ width: 200 }}
              showSearch
              optionFilterProp="label"
              value={groupFilter}
              onChange={setGroupFilter}
              options={groupOptions}
            />
            <Segmented
              size="small"
              value={selectionMode}
              onChange={(v) => setSelectionMode(v as 'append' | 'replace')}
              options={[
                { label: '追加', value: 'append' },
                { label: '替换', value: 'replace' },
              ]}
            />
            <span style={{ fontSize: 12, color: '#64748b' }}>
              已选 {selectedIds.length} / 当前 {visibleCases.length}
            </span>
          </Space>

          <Space size={6} wrap>
            <Button
              size="small"
              onClick={() => applyQuickSelect(visibleCases.map((c) => c.id))}
            >
              全选当前
            </Button>
            <Button
              size="small"
              danger
              data-testid="wb-batch-select-failed"
              onClick={() =>
                applyQuickSelect(
                  visibleCases
                    .filter((c) => {
                      const s = resolveCaseStatus(c.color_tag, statuses[c.id]?.status);
                      return s === 'failed' || s === 'error';
                    })
                    .map((c) => c.id)
                )
              }
            >
              仅选失败/错误
            </Button>
            <Button size="small" onClick={() => setSelectedIds([])}>
              清空
            </Button>
          </Space>
        </div>

        <Table
          size="small"
          pagination={{ pageSize: 10 }}
          rowKey={(r) => r.id}
          dataSource={visibleCases}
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
                <span style={{ fontWeight: 700, fontSize: 12, color: METHOD_TEXT_COLOR[m?.toUpperCase()] || '#475569' }}>
                  {m}
                </span>
              ),
            },
            { title: '接口名称', dataIndex: 'title', ellipsis: true },
            {
              title: '分组',
              dataIndex: 'group_path',
              width: 150,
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
          ]}
        />
      </Modal>

      <Modal
        title="批量执行结果"
        open={Boolean(activeResult)}
        onCancel={() => {
          setLocalResult(null);
          onClearExternalResult?.();
        }}
        width={760}
        footer={
          <Button
            type="primary"
            onClick={() => {
              setLocalResult(null);
              onClearExternalResult?.();
            }}
          >
            关闭
          </Button>
        }
      >
        {activeResult && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <Space size={12} wrap>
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
                      data-testid={`wb-batch-detail-btn-${record.test_case_id || '0'}`}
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
        {detailRow && (
          <ExecutionResultView result={toExecutionResultData(detailRow)} />
        )}
      </Modal>
    </>
  );
}
