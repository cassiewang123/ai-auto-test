import { useMemo, useState } from 'react';
import { Button, Descriptions, Drawer, Input, Table, Tabs } from 'antd';
import { DownloadOutlined, SearchOutlined } from '@ant-design/icons';
import ParamAuditDetail from './ParamAuditDetail';
import {
  compactJson,
  formatTimestamp,
  type AutoTestRun,
  type CaseResult,
  type PlanItem,
} from '../types';

interface AutoTestRunDrawerProps {
  open: boolean;
  loading: boolean;
  run: AutoTestRun | null;
  onClose: () => void;
  onExport: (run: AutoTestRun) => void;
}

const STATUS_LABELS: Record<string, string> = {
  queued: '排队中',
  running: '执行中',
  succeeded: '已完成',
  failed: '失败',
  passed: '通过',
  skipped: '跳过',
  error: '错误',
};

function statusBadge(value?: string) {
  const key = value || 'unknown';
  return (
    <span className={`at-badge is-${key}`}>{STATUS_LABELS[key] || key}</span>
  );
}

function methodBadge(method?: string) {
  const m = (method || 'GET').toUpperCase();
  return <span className={`at-method is-${m.toLowerCase()}`}>{m}</span>;
}

export default function AutoTestRunDrawer({
  open,
  loading,
  run,
  onClose,
  onExport,
}: AutoTestRunDrawerProps) {
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [keyword, setKeyword] = useState('');

  const results = useMemo(
    () => run?.report?.execution?.results || [],
    [run]
  );
  const plans = useMemo(() => run?.report?.analysis?.plans || [], [run]);
  const summary = run?.report?.execution?.summary || run?.summary;

  const filteredResults = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return results.filter((item) => {
      if (statusFilter === 'fixed' && !item.param_fixed) return false;
      if (
        statusFilter !== 'all' &&
        statusFilter !== 'fixed' &&
        item.status !== statusFilter
      ) {
        return false;
      }
      if (!kw) return true;
      return (
        (item.title || '').toLowerCase().includes(kw) ||
        (item.url || '').toLowerCase().includes(kw) ||
        (item.related_table || '').toLowerCase().includes(kw)
      );
    });
  }, [results, statusFilter, keyword]);

  const resultColumns = [
    {
      title: '接口',
      key: 'title',
      width: 320,
      render: (_: unknown, record: CaseResult) => (
        <div className="at-ep-cell">
          <span className="at-ep-title">{record.title}</span>
          <div className="at-ep-route">
            {methodBadge(record.method)}
            <span className="at-ep-url">{record.url}</span>
          </div>
          {record.param_fixed && (
            <span className="at-ep-source">
              已按源码修正传参
              {record.original_method && record.original_method !== record.method
                ? `（${record.original_method} → ${record.method}）`
                : ''}
            </span>
          )}
        </div>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 90,
      render: (value: string) => statusBadge(value),
    },
    {
      title: 'HTTP',
      width: 72,
      render: (_: unknown, record: CaseResult) =>
        record.response?.status_code ?? '-',
    },
    {
      title: '关联表',
      dataIndex: 'related_table',
      width: 150,
      render: (value?: string | null) =>
        value ? <span className="at-mono-compact">{value}</span> : '-',
    },
    {
      title: '生成变量',
      dataIndex: 'generated_variables',
      render: (value?: Record<string, unknown>) => (
        <span className="at-mono-compact">{compactJson(value, 120)}</span>
      ),
    },
    {
      title: '耗时(s)',
      dataIndex: 'duration',
      width: 82,
      render: (value?: number) => (value == null ? '-' : value.toFixed(3)),
    },
    {
      title: '说明',
      key: 'error',
      width: 240,
      render: (_: unknown, record: CaseResult) =>
        record.error || record.skip_reason || '-',
    },
  ];

  const planColumns = [
    {
      title: '接口',
      key: 'title',
      width: 300,
      render: (_: unknown, record: PlanItem) => (
        <div className="at-ep-cell">
          <span className="at-ep-title">{record.title}</span>
          <div className="at-ep-route">
            {methodBadge(record.corrected_method || record.method)}
            <span className="at-ep-url">{record.url}</span>
          </div>
        </div>
      ),
    },
    {
      title: '传参校验',
      key: 'audit',
      width: 150,
      render: (_: unknown, record: PlanItem) => {
        const audit = record.param_audit;
        if (!audit) return <span className="at-badge">未校验</span>;
        if (audit.status === 'mismatch') {
          return (
            <span className="at-badge is-mismatch">
              {audit.error_count} 处有误
            </span>
          );
        }
        if (audit.status === 'valid') {
          return <span className="at-badge is-valid">传参正确</span>;
        }
        return <span className="at-badge">未匹配源码</span>;
      },
    },
    {
      title: '关联表',
      dataIndex: 'related_table',
      width: 160,
      render: (val?: string | null) => val || '-',
    },
    {
      title: '造数变量',
      dataIndex: 'generated_variables',
      render: (val?: Record<string, unknown>) => (
        <span className="at-mono-compact">{compactJson(val, 140)}</span>
      ),
    },
  ];

  return (
    <Drawer
      title={run?.name || '测试详情'}
      size="min(1180px, 94vw)"
      open={open}
      onClose={onClose}
      extra={
        run && (
          <Button
            icon={<DownloadOutlined />}
            disabled={['queued', 'running'].includes(run.status)}
            onClick={() => onExport(run)}
          >
            导出报告
          </Button>
        )
      }
    >
      {loading ? (
        <div style={{ color: '#64748b', padding: 12 }}>加载中...</div>
      ) : run ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {summary && (
            <div className="at-summary-bar">
              <div className="at-metric">
                <span className="at-metric-label">总数</span>
                <span className="at-metric-value">{summary.total || 0}</span>
              </div>
              <div className="at-metric">
                <span className="at-metric-label">通过</span>
                <span className="at-metric-value is-passed">
                  {summary.passed || 0}
                </span>
              </div>
              <div className="at-metric">
                <span className="at-metric-label">失败</span>
                <span className="at-metric-value is-failed">
                  {summary.failed || 0}
                </span>
              </div>
              <div className="at-metric">
                <span className="at-metric-label">错误</span>
                <span className="at-metric-value is-failed">
                  {summary.error || 0}
                </span>
              </div>
              <div className="at-metric">
                <span className="at-metric-label">跳过</span>
                <span className="at-metric-value is-warn">
                  {summary.skipped || 0}
                </span>
              </div>
              <div className="at-metric">
                <span className="at-metric-label">修正传参</span>
                <span className="at-metric-value">
                  {summary.param_fixed_count || 0}
                </span>
              </div>
              <div className="at-metric">
                <span className="at-metric-label">耗时(s)</span>
                <span className="at-metric-value">
                  {(summary.duration || 0).toFixed(2)}
                </span>
              </div>
            </div>
          )}

          <Tabs
            items={[
              {
                key: 'cases',
                label: `接口明细 (${results.length})`,
                children: (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        flexWrap: 'wrap',
                        gap: 8,
                      }}
                    >
                      <div className="at-filter-pills">
                        {[
                          { key: 'all', label: `全部 ${results.length}` },
                          {
                            key: 'passed',
                            label: `通过 ${results.filter((r) => r.status === 'passed').length}`,
                          },
                          {
                            key: 'failed',
                            label: `失败 ${results.filter((r) => r.status === 'failed').length}`,
                          },
                          {
                            key: 'error',
                            label: `错误 ${results.filter((r) => r.status === 'error').length}`,
                          },
                          {
                            key: 'skipped',
                            label: `跳过 ${results.filter((r) => r.status === 'skipped').length}`,
                          },
                          {
                            key: 'fixed',
                            label: `已修正传参 ${results.filter((r) => r.param_fixed).length}`,
                          },
                        ].map((item) => (
                          <button
                            key={item.key}
                            type="button"
                            className={`at-pill ${
                              statusFilter === item.key ? 'is-active' : ''
                            }`}
                            onClick={() => setStatusFilter(item.key)}
                          >
                            {item.label}
                          </button>
                        ))}
                      </div>
                      <Input
                        allowClear
                        size="small"
                        prefix={<SearchOutlined style={{ color: '#94a3b8' }} />}
                        placeholder="筛选接口 / URL / 表名"
                        style={{ width: 220 }}
                        value={keyword}
                        onChange={(e) => setKeyword(e.target.value)}
                      />
                    </div>
                    <div className="at-table-wrap">
                      <Table
                        rowKey={(record: CaseResult) => `${record.case_id}-${record.url}`}
                        size="small"
                        columns={resultColumns}
                        dataSource={filteredResults}
                        pagination={{ pageSize: 20, showSizeChanger: true }}
                        scroll={{ x: 1180 }}
                        expandable={{
                          expandedRowRender: (record) => (
                            <div className="at-audit-detail">
                              <div className="at-json-pair">
                                <div className="at-json-block">
                                  <div className="at-detail-section-title">
                                    实际请求
                                  </div>
                                  <pre>
                                    {JSON.stringify(record.request || {}, null, 2)}
                                  </pre>
                                </div>
                                <div className="at-json-block">
                                  <div className="at-detail-section-title">
                                    响应结果
                                  </div>
                                  <pre>
                                    {JSON.stringify(record.response || {}, null, 2)}
                                  </pre>
                                </div>
                                <div className="at-json-block">
                                  <div className="at-detail-section-title">
                                    接口断言
                                  </div>
                                  <pre>
                                    {JSON.stringify(record.assertions || [], null, 2)}
                                  </pre>
                                </div>
                                <div className="at-json-block">
                                  <div className="at-detail-section-title">
                                    数据库断言
                                  </div>
                                  <pre>
                                    {JSON.stringify(
                                      record.db_assertions || [],
                                      null,
                                      2
                                    )}
                                  </pre>
                                </div>
                              </div>
                            </div>
                          ),
                        }}
                      />
                    </div>
                  </div>
                ),
              },
              {
                key: 'plans',
                label: `传参校验与造数方案 (${plans.length})`,
                children: (
                  <div className="at-table-wrap">
                    <Table
                      rowKey="case_id"
                      size="small"
                      columns={planColumns}
                      dataSource={plans}
                      pagination={{ pageSize: 20 }}
                      scroll={{ x: 960 }}
                      expandable={{
                        expandedRowRender: (record) => (
                          <ParamAuditDetail plan={record} />
                        ),
                      }}
                    />
                  </div>
                ),
              },
              {
                key: 'overview',
                label: '运行信息',
                children: (
                  <Descriptions bordered size="small" column={2}>
                    <Descriptions.Item label="状态">
                      {statusBadge(run.status)}
                    </Descriptions.Item>
                    <Descriptions.Item label="接口分组">
                      {run.group_path}
                    </Descriptions.Item>
                    <Descriptions.Item label="进度">
                      {run.progress || '-'}
                    </Descriptions.Item>
                    <Descriptions.Item label="创建时间">
                      {formatTimestamp(run.created_at)}
                    </Descriptions.Item>
                    <Descriptions.Item label="完成时间">
                      {formatTimestamp(run.finished_at)}
                    </Descriptions.Item>
                    <Descriptions.Item label="错误信息">
                      {run.error_message || '-'}
                    </Descriptions.Item>
                  </Descriptions>
                ),
              },
            ]}
          />
        </div>
      ) : null}
    </Drawer>
  );
}
