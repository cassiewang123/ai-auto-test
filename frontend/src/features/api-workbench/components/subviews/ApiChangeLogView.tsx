import { Card, Col, Empty, Row, Spin, Table, Tag, Timeline } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { changeLogApi, historyApi, type CallHistoryRecord } from '../../../../services/api';
import { formatRelativeTime } from '../../../../utils/httpResponse';

export interface ApiChangeLogViewProps {
  caseId: string;
  onReplayHistory?: (record: CallHistoryRecord) => void;
}

export default function ApiChangeLogView({
  caseId,
  onReplayHistory,
}: ApiChangeLogViewProps) {
  const logsQuery = useQuery({
    queryKey: ['api-workbench', 'change-logs', caseId],
    queryFn: async () => {
      const res = await changeLogApi.getByCaseId(caseId);
      return Array.isArray(res.data) ? res.data : [];
    },
    enabled: Boolean(caseId),
  });

  const historyQuery = useQuery({
    queryKey: ['api-workbench', 'case-history', caseId],
    queryFn: async () => {
      const res = await historyApi.list({
        test_case_id: caseId,
        page: 1,
        page_size: 20,
      });
      return Array.isArray(res.data) ? res.data : [];
    },
    enabled: Boolean(caseId),
  });

  return (
    <Row gutter={16} data-testid="wb-history-view">
      <Col xs={24} lg={10}>
        <Card size="small" title="变更时间线">
          {logsQuery.isLoading ? (
            <div style={{ padding: 20, textAlign: 'center' }}>
              <Spin size="small" />
            </div>
          ) : (logsQuery.data?.length ?? 0) === 0 ? (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无变更记录" />
          ) : (
            <Timeline
              items={(logsQuery.data ?? []).map((item: any, idx: number) => ({
                key: item.id || idx,
                content: (
                  <div style={{ fontSize: 12 }}>
                    <div style={{ fontWeight: 600 }}>
                      {item.action || item.change_type || '更新'}
                    </div>
                    <div style={{ color: '#64748b' }}>
                      {item.summary || item.description || '修改了接口定义'}
                    </div>
                    <div style={{ color: '#94a3b8', marginTop: 2 }}>
                      {item.created_at ? formatRelativeTime(item.created_at) : ''}
                    </div>
                  </div>
                ),
              }))}
            />
          )}
        </Card>
      </Col>

      <Col xs={24} lg={14}>
        <Card size="small" title="近期执行历史">
          <Table
            size="small"
            loading={historyQuery.isLoading}
            pagination={false}
            rowKey={(r) => r.id}
            dataSource={historyQuery.data ?? []}
            locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无执行历史" /> }}
            onRow={(record) => ({
              style: onReplayHistory ? { cursor: 'pointer' } : undefined,
              onClick: () => onReplayHistory?.(record),
            })}
            columns={[
              {
                title: '状态',
                dataIndex: 'status',
                width: 86,
                render: (s: string) => (
                  <Tag
                    color={s === 'passed' ? 'green' : s === 'failed' ? 'red' : 'orange'}
                    style={{ margin: 0 }}
                  >
                    {s}
                  </Tag>
                ),
              },
              {
                title: 'HTTP',
                dataIndex: 'status_code',
                width: 72,
                render: (c: number | null) => c ?? '-',
              },
              {
                title: '耗时',
                dataIndex: 'duration',
                width: 90,
                render: (d: number) => (d ? `${d.toFixed(2)}s` : '-'),
              },
              {
                title: '执行时间',
                dataIndex: 'executed_at',
                render: (t: string) => formatRelativeTime(t),
              },
            ]}
          />
        </Card>
      </Col>
    </Row>
  );
}
