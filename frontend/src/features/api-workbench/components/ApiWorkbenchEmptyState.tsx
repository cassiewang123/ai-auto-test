import { Button, Card, Col, Row, Space, Statistic, Typography } from 'antd';
import {
  ApiOutlined,
  FolderOutlined,
  ImportOutlined,
  PlusOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';

export interface ApiWorkbenchEmptyStateProps {
  caseCount: number;
  groupCount: number;
  onNewDraft: () => void;
  onNewCase?: () => void;
  onImportCurl?: () => void;
}

export default function ApiWorkbenchEmptyState({
  caseCount,
  groupCount,
  onNewDraft,
  onNewCase,
  onImportCurl,
}: ApiWorkbenchEmptyStateProps) {
  const navigate = useNavigate();

  return (
    <div className="wb-empty-state" data-testid="wb-empty-state">
      <div className="wb-empty-inner">
        <Typography.Title level={3} style={{ marginTop: 0, marginBottom: 6 }}>
          API 工作台
        </Typography.Title>
        <Typography.Paragraph type="secondary" style={{ marginBottom: 20 }}>
          在左侧目录树单击接口快速预览、双击固定标签，或直接创建临时请求调试。
        </Typography.Paragraph>

        <Row gutter={12} style={{ marginBottom: 20 }}>
          <Col xs={12}>
            <Card size="small">
              <Statistic
                title="当前项目接口"
                value={caseCount}
                prefix={<ApiOutlined style={{ color: '#4f46e5' }} />}
              />
            </Card>
          </Col>
          <Col xs={12}>
            <Card size="small">
              <Statistic
                title="接口分组"
                value={groupCount}
                prefix={<FolderOutlined style={{ color: '#0891b2' }} />}
              />
            </Card>
          </Col>
        </Row>

        <Card size="small" title="快速开始">
          <Space wrap size={12}>
            <Button
              type="primary"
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
            <Button icon={<ImportOutlined />} onClick={() => navigate('/import')}>
              OpenAPI / Postman 导入
            </Button>
          </Space>
        </Card>

        <div style={{ marginTop: 18, color: '#94a3b8', fontSize: 12 }}>
          快捷键：<code>⌘/Ctrl + Enter</code> 发送请求 · <code>⌘/Ctrl + S</code> 保存 ·{' '}
          <code>⌘/Ctrl + K</code> 搜索接口 · <code>⌘/Ctrl + \</code> 切换上下/左右分屏
        </div>
      </div>
    </div>
  );
}
