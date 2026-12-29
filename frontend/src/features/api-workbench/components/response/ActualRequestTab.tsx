import { Button, Descriptions, Empty, Space, Tag, message } from 'antd';
import { CopyOutlined } from '@ant-design/icons';
import { copyTextToClipboard } from '../../../../utils/clipboard';
import { toCurl } from '../../../../utils/tools/curl';
import CodeMirrorEditor from '../editor/CodeMirrorEditor';
import { METHOD_TEXT_COLOR } from '../tabs/RequestTabBar';

export interface ActualRequestTabProps {
  request: any;
}

export default function ActualRequestTab({ request }: ActualRequestTabProps) {
  if (!request) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无实际请求报文" />;
  }

  const method = String(request.method || 'GET').toUpperCase();
  const url = String(request.url || '');
  const headers = (request.headers ?? {}) as Record<string, string>;
  const params = (request.params ?? {}) as Record<string, unknown>;
  const body = request.body;

  async function handleCopyActualCurl() {
    try {
      await copyTextToClipboard(toCurl({ method, url, headers, params, body }));
      message.success('已复制实际发送的 cURL');
    } catch {
      message.error('复制失败');
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }} data-testid="wb-actual-request">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
        <Space size={8} style={{ minWidth: 0 }}>
          <Tag
            style={{
              margin: 0,
              fontWeight: 700,
              color: METHOD_TEXT_COLOR[method] || '#334155',
            }}
          >
            {method}
          </Tag>
          <code style={{ wordBreak: 'break-all', fontSize: 12.5 }}>{url}</code>
        </Space>
        <Button size="small" icon={<CopyOutlined />} onClick={() => void handleCopyActualCurl()}>
          复制实际 cURL
        </Button>
      </div>

      <Descriptions size="small" column={1} bordered>
        <Descriptions.Item label="Query Params">
          <pre style={{ margin: 0, fontSize: 12 }}>
            {Object.keys(params).length > 0 ? JSON.stringify(params, null, 2) : '(无)'}
          </pre>
        </Descriptions.Item>
        <Descriptions.Item label="Headers">
          <pre style={{ margin: 0, fontSize: 12 }}>
            {Object.keys(headers).length > 0 ? JSON.stringify(headers, null, 2) : '(无)'}
          </pre>
        </Descriptions.Item>
      </Descriptions>

      {body !== null && body !== undefined && body !== '' && (
        <div>
          <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>请求体</div>
          <CodeMirrorEditor
            value={typeof body === 'string' ? body : JSON.stringify(body, null, 2)}
            language={typeof body === 'string' ? 'text' : 'json'}
            readOnly
            minHeight="90px"
            maxHeight="260px"
          />
        </div>
      )}
    </div>
  );
}
