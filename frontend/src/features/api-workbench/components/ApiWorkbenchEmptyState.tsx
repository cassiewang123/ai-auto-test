import { Button, Card, Col, List, Row, Space, Statistic, Tag, Typography } from 'antd';
import {
  ApiOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  FolderOutlined,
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
      <div className="wb-empty-inner">
        <Typography.Title level={3} style={{ marginTop: 0, marginBottom: 6 }}>
          API 工作台
        </Typography.Title>
        <Typography.Paragraph type="secondary" style={{ marginBottom: 16 }}>
          在左侧目录树单击接口快速预览、双击固定标签；也可切到顶部「列表视图」批量运维或直接发起临时调试。
        </Typography.Paragraph>

        <Row gutter={[12, 12]} style={{ marginBottom: 16 }}>
          <Col xs={12} sm={6}>
            <Card size="small">
              <Statistic
                title="接口总数"
                value={caseCount}
                prefix={<ApiOutlined style={{ color: '#4f46e5' }} />}
              />
            </Card>
          </Col>
          <Col xs={12} sm={6}>
            <Card size="small">
              <Statistic
                title="接口分组"
                value={groupCount}
                prefix={<FolderOutlined style={{ color: '#0891b2' }} />}
              />
            </Card>
          </Col>
          <Col xs={12} sm={6}>
            <Card size="small">
              <Statistic
                title="通过"
                value={statusCounts?.passed ?? 0}
                styles={{ content: { color: STATUS_META.passed.color } }}
                prefix={<CheckCircleOutlined />}
              />
            </Card>
          </Col>
          <Col xs={12} sm={6}>
            <Card size="small">
              <Statistic
                title="失败 / 错误"
                value={(statusCounts?.failed ?? 0) + (statusCounts?.error ?? 0)}
                styles={{ content: { color: STATUS_META.failed.color } }}
                prefix={<CloseCircleOutlined />}
              />
            </Card>
          </Col>
        </Row>

        <Card size="small" title="快速开始" style={{ marginBottom: 16 }}>
          <Space wrap size={10}>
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
        </Card>

        {recentHistory.length > 0 && (
          <Card size="small" title="最近执行">
            <List
              size="small"
              dataSource={recentHistory.slice(0, 6)}
              renderItem={(item) => {
                const method = (item.method || 'GET').toUpperCase();
                const meta = STATUS_META[item.status] || STATUS_META.none;
                return (
                  <List.Item
                    style={{
                      cursor: onReplayHistory ? 'pointer' : undefined,
                      paddingInline: 4,
                    }}
                    onClick={() => onReplayHistory?.(item)}
                  >
                    <Space size={8} style={{ minWidth: 0, flex: 1 }}>
                      <span
                        style={{
                          fontWeight: 700,
                          fontSize: 11,
                          minWidth: 38,
                          color: METHOD_TEXT_COLOR[method] || '#475569',
                        }}
                      >
                        {method}
                      </span>
                      <Typography.Text ellipsis style={{ maxWidth: 400 }}>
                        {item.title || item.url}
                      </Typography.Text>
                    </Space>
                    <Space size={8} style={{ flex: 'none' }}>
                      <Tag color={meta.tagColor} style={{ margin: 0 }}>
                        {item.status_code ?? meta.label}
                      </Tag>
                      <span style={{ fontSize: 11, color: '#94a3b8' }}>
                        {formatRelativeTime(item.executed_at)}
                      </span>
                    </Space>
                  </List.Item>
                );
              }}
            />
          </Card>
        )}

        <div style={{ marginTop: 14, color: '#94a3b8', fontSize: 12 }}>
          快捷键：<code>⌘/Ctrl + Enter</code> 发送请求 · <code>⌘/Ctrl + S</code> 保存 ·{' '}
          <code>⌘/Ctrl + K</code> 搜索接口 · <code>⌘/Ctrl + \</code> 切换上下/左右分屏
        </div>
      </div>
    </div>
  );
}
