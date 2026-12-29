import { Empty, Spin, Tag, message } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { historyApi, type CallHistoryRecord } from '../../../../services/api';
import { formatRelativeTime } from '../../../../utils/httpResponse';
import { workbenchQueryKeys } from '../../hooks/useApiTreeQuery';
import { METHOD_TEXT_COLOR } from '../tabs/RequestTabBar';

export interface SidebarHistoryListProps {
  projectId?: string | null;
  onReplay: (record: CallHistoryRecord) => void;
}

const STATUS_COLOR: Record<string, string> = {
  passed: 'green',
  failed: 'red',
  error: 'orange',
  skipped: 'default',
};

export default function SidebarHistoryList({
  projectId,
  onReplay,
}: SidebarHistoryListProps) {
  const { data: records = [], isLoading } = useQuery({
    queryKey: workbenchQueryKeys.history(projectId),
    queryFn: async () => {
      const res = await historyApi.list({
        page: 1,
        page_size: 50,
        project_id: projectId || undefined,
      });
      return Array.isArray(res?.data) ? res.data : [];
    },
  });

  async function handleSelect(item: CallHistoryRecord) {
    if (item.record_kind === 'execution_job') {
      onReplay(item);
      return;
    }
    try {
      const res = await historyApi.get(item.id);
      onReplay(res.data || item);
    } catch (err: any) {
      message.error(err?.message || '读取历史记录失败');
    }
  }

  if (isLoading) {
    return (
      <div style={{ padding: 24, textAlign: 'center' }}>
        <Spin size="small" />
      </div>
    );
  }

  if (records.length === 0) {
    return (
      <Empty
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        description="暂无调用历史"
        style={{ marginTop: 40 }}
      />
    );
  }

  return (
    <div className="wb-history-list" data-testid="wb-sidebar-history">
      {records.map((item) => {
        const method = (item.method || 'GET').toUpperCase();
        return (
          <button
            key={item.id}
            type="button"
            className="wb-history-item"
            onClick={() => void handleSelect(item)}
            title={item.url}
          >
            <div className="wb-history-item-top">
              <span
                className="wb-tree-method"
                style={{ color: METHOD_TEXT_COLOR[method] || '#475569' }}
              >
                {method === 'DELETE' ? 'DEL' : method.slice(0, 4)}
              </span>
              <span className="wb-history-url">{item.title || item.url}</span>
            </div>
            <div className="wb-history-meta">
              <Tag
                color={STATUS_COLOR[item.status] || 'default'}
                style={{ margin: 0, fontSize: 10, lineHeight: '16px', padding: '0 4px' }}
              >
                {item.status_code ?? item.status}
              </Tag>
              <span>{item.duration ? `${item.duration.toFixed(2)}s` : '-'}</span>
              <span style={{ marginLeft: 'auto' }}>
                {formatRelativeTime(item.executed_at)}
              </span>
            </div>
          </button>
        );
      })}
    </div>
  );
}
