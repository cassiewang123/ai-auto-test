import { Button, Space, Tag, Typography } from 'antd';
import {
  ApiOutlined,
  ImportOutlined,
  PlusOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import type { CallHistoryRecord } from '../../../services/api';
import { formatRelativeTime } from '../../../utils/httpResponse';
import { STATUS_META, type StatusCounts } from '../utils/caseStatus';
import { METHOD_TEXT_COLOR } from './tabs/RequestTabBar';

export interface ApiWorkbenchEmptyStateProps {
  caseCount: number;
  groupCount: number;
  statusCounts?: StatusCounts;
  recentHistory?: CallHistoryRecord[];
  onNewDraft: () => void;
  onNewCase?: () => void;
  onImportCurl?: () => void;
  onOpenImport?: () => void;
  onOpenFirstCase?: () => void;
  onReplayHistory?: (record: CallHistoryRecord) => void;
}

export default function ApiWorkbenchEmptyState({
  caseCount,
  groupCount,
  statusCounts,
  recentHistory = [],
  onNewDraft,
  onNewCase,
  onImportCurl,
  onOpenImport,
  onOpenFirstCase,
  onReplayHistory,
}: ApiWorkbenchEmptyStateProps) {
  const navigate = useNavigate();

  return (
    <div className="wb-empty-state" data-testid="wb-empty-state">
      <div className="wb-empty-card">
        <Typography.Title
          level={3}
          style={{ marginTop: 0, marginBottom: 6, color: '#1a1f23', letterSpacing: '-0.02em' }}
        >
          API 工作台
        </Typography.Title>
        <Typography.Paragraph style={{ marginBottom: 0, color: '#56606b', fontSize: 13.5 }}>
          从左侧目录选择接口即可左编右果调试；也可切到顶部列表视图批量运维或直接导入接口文档。
        </Typography.Paragraph>

        <div className="wb-empty-metrics">
          <span className="wb-empty-metric-item">
            <strong style={{ color: '#1a1f23' }}>{caseCount}</strong> 个接口
          </span>
          <span className="wb-empty-metric-item">
            <strong style={{ color: '#1a1f23' }}>{groupCount}</strong> 个分组
          </span>
          <span className="wb-empty-metric-item">
            <span className="wb-empty-metric-dot" style={{ background: '#10b981' }} />
            {statusCounts?.passed ?? 0} 通过
          </span>
          <span className="wb-empty-metric-item">
            <span className="wb-empty-metric-dot" style={{ background: '#ef4444' }} />
            {(statusCounts?.failed ?? 0) + (statusCounts?.error ?? 0)} 失败/错误
          </span>
          <span className="wb-empty-metric-item">
            <span className="wb-empty-metric-dot" style={{ background: '#94a3b8' }} />
            {statusCounts?.none ?? 0} 未执行
          </span>
        </div>

        <Space wrap size={8}>
          {caseCount > 0 && onOpenFirstCase && (
            <Button type="primary" icon={<ApiOutlined />} onClick={onOpenFirstCase}>
              打开首个接口
            </Button>
          )}
          <Button
            type={caseCount > 0 ? 'default' : 'primary'}
            icon={<ThunderboltOutlined />}
            onClick={onNewDraft}
            data-testid="wb-empty-new-draft"
          >
            新建临时请求
          </Button>
          {onNewCase && (
            <Button icon={<PlusOutlined />} onClick={onNewCase}>
              新建接口
            </Button>
          )}
          {onImportCurl && (
            <Button icon={<ImportOutlined />} onClick={onImportCurl}>
              导入 cURL
            </Button>
          )}
          <Button
            icon={<ImportOutlined />}
            onClick={() => (onOpenImport ? onOpenImport() : navigate('/import'))}
          >
            接口导入（OpenAPI / Postman / 文档等）
          </Button>
        </Space>

        {recentHistory.length > 0 && (
          <div className="wb-empty-history">
            <div
              style={{
                fontSize: 12,
                fontWeight: 600,
                color: '#434a52',
                marginBottom: 8,
              }}
            >
              最近执行
            </div>
            {recentHistory.slice(0, 6).map((item, idx) => {
              const method = (item.method || 'GET').toUpperCase();
              const meta = STATUS_META[item.status] || STATUS_META.none;
              return (
                <div
                  key={item.id ?? `${method}-${idx}`}
                  className="wb-empty-history-row"
                  onClick={() => onReplayHistory?.(item)}
                >
                  <Space size={8} style={{ minWidth: 0, flex: 1 }}>
                    <span
                      style={{
                        fontFamily: '"SF Mono", "JetBrains Mono", Menlo, monospace',
                        fontWeight: 700,
                        fontSize: 10.5,
                        minWidth: 36,
                        color: METHOD_TEXT_COLOR[method] || '#434a52',
                      }}
                    >
                      {method === 'DELETE' ? 'DEL' : method}
                    </span>
                    <Typography.Text ellipsis style={{ maxWidth: 400, color: '#1a1f23' }}>
                      {item.title || item.url}
                    </Typography.Text>
                  </Space>
                  <Space size={8} style={{ flex: 'none' }}>
                    <Tag color={meta.tagColor} style={{ margin: 0 }}>
                      {item.status_code ?? meta.label}
                    </Tag>
                    <span style={{ fontSize: 11.5, color: '#56606b' }}>
                      {formatRelativeTime(item.executed_at)}
                    </span>
                  </Space>
                </div>
              );
            })}
          </div>
        )}

        <div style={{ marginTop: 18, color: '#56606b', fontSize: 11.5 }}>
          快捷键：<code>⌘/Ctrl + Enter</code> 发送请求 · <code>⌘/Ctrl + S</code> 保存 ·{' '}
          <code>⌘/Ctrl + K</code> 搜索接口 · <code>⌘/Ctrl + \</code> 切换左右/上下分屏
        </div>
      </div>
    </div>
  );
}
