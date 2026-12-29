import { useMemo, useState } from 'react';
import { Button, Empty, Segmented, Space, Tag } from 'antd';
import { DownloadOutlined, FileOutlined } from '@ant-design/icons';
import { formatByteSize, renderResponseBody } from '../../../../utils/httpResponse';
import CodeMirrorEditor from '../editor/CodeMirrorEditor';
import JsonPathTreeViewer from '../editor/JsonPathTreeViewer';

interface BinaryPayload {
  filename: string;
  content_type: string;
  size: number;
  base64: string;
}

function getBinaryPayload(body: unknown): BinaryPayload | null {
  if (
    body &&
    typeof body === 'object' &&
    (body as Record<string, unknown>).__binary__ === true &&
    typeof (body as Record<string, unknown>).base64 === 'string'
  ) {
    const val = body as Record<string, unknown>;
    return {
      filename: String(val.filename || 'response.bin'),
      content_type: String(val.content_type || 'application/octet-stream'),
      size: Number(val.size || 0),
      base64: String(val.base64),
    };
  }
  return null;
}

function downloadBinary(payload: BinaryPayload) {
  const binary = window.atob(payload.base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  const url = URL.createObjectURL(new Blob([bytes], { type: payload.content_type }));
  const link = document.createElement('a');
  link.href = url;
  link.download = payload.filename.replace(/[\\/]/g, '_');
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export interface ResponseBodyTabProps {
  body: unknown;
  text: string;
  headers: Record<string, string>;
  onAddAssertion?: (jsonPath: string, value: unknown) => void;
  onAddExtract?: (jsonPath: string, value: unknown) => void;
}

type BodyViewMode = 'tree' | 'pretty' | 'raw' | 'preview';

export default function ResponseBodyTab({
  body,
  text,
  headers,
  onAddAssertion,
  onAddExtract,
}: ResponseBodyTabProps) {
  const binary = useMemo(() => getBinaryPayload(body), [body]);
  const jsonData = useMemo(() => {
    if (binary) return null;
    if (body !== null && typeof body === 'object') return body;
    if (typeof text === 'string' && text.trim().match(/^[[{]/)) {
      try {
        return JSON.parse(text);
      } catch {
        return null;
      }
    }
    return null;
  }, [binary, body, text]);

  const [mode, setMode] = useState<BodyViewMode>(jsonData !== null ? 'tree' : 'pretty');
  const prettyText = useMemo(() => renderResponseBody(body, text), [body, text]);
  const contentType = useMemo(() => {
    for (const [k, v] of Object.entries(headers ?? {})) {
      if (k.toLowerCase() === 'content-type') return String(v).toLowerCase();
    }
    return '';
  }, [headers]);

  if (binary) {
    return (
      <div
        style={{
          padding: 20,
          border: '1px solid #e5e7eb',
          borderRadius: 8,
          background: '#f8fafc',
          display: 'flex',
          alignItems: 'center',
          gap: 14,
        }}
      >
        <FileOutlined style={{ fontSize: 28, color: '#4f46e5' }} />
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontWeight: 600 }}>{binary.filename}</div>
          <Space size={6} style={{ marginTop: 4 }}>
            <Tag>{binary.content_type}</Tag>
            <Tag color="blue">{formatByteSize(binary.size)}</Tag>
          </Space>
        </div>
        <Button
          type="primary"
          icon={<DownloadOutlined />}
          onClick={() => downloadBinary(binary)}
        >
          下载文件
        </Button>
      </div>
    );
  }

  const effectiveMode: BodyViewMode =
    mode === 'tree' && jsonData === null ? 'pretty' : mode;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <Segmented
          size="small"
          value={effectiveMode}
          onChange={(v) => setMode(v as BodyViewMode)}
          options={[
            { label: '树形拾取', value: 'tree', disabled: jsonData === null },
            { label: 'Pretty', value: 'pretty' },
            { label: 'Raw', value: 'raw' },
            { label: '预览', value: 'preview' },
          ]}
          data-testid="wb-response-body-mode"
        />
        {effectiveMode === 'tree' && jsonData !== null && (
          <span style={{ fontSize: 11.5, color: '#64748b' }}>
            悬浮节点可一键添加断言或提取变量
          </span>
        )}
      </div>

      {effectiveMode === 'tree' && jsonData !== null && (
        <JsonPathTreeViewer
          data={jsonData}
          onAddAssertion={onAddAssertion}
          onAddExtract={onAddExtract}
        />
      )}

      {effectiveMode === 'pretty' && (
        <CodeMirrorEditor
          value={prettyText}
          language={jsonData !== null ? 'json' : contentType.includes('xml') ? 'xml' : 'text'}
          readOnly
          minHeight="160px"
          maxHeight="420px"
          data-testid="wb-response-pretty"
        />
      )}

      {effectiveMode === 'raw' && (
        <pre
          data-testid="wb-response-raw"
          style={{
            background: '#0f172a',
            color: '#e2e8f0',
            padding: 12,
            borderRadius: 6,
            fontSize: 12.5,
            margin: 0,
            overflow: 'auto',
            whiteSpace: 'pre-wrap',
            wordBreak: 'break-word',
          }}
        >
          {text || prettyText || '(空)'}
        </pre>
      )}

      {effectiveMode === 'preview' &&
        (contentType.includes('html') || (text || '').trim().startsWith('<')) ? (
        <iframe
          title="HTML 安全预览"
          sandbox=""
          srcDoc={text || prettyText}
          style={{
            width: '100%',
            minHeight: 260,
            border: '1px solid #e5e7eb',
            borderRadius: 6,
            background: '#fff',
          }}
        />
      ) : effectiveMode === 'preview' ? (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="当前响应类型不支持富文本预览，请切换至 Pretty 或树形拾取"
        />
      ) : null}
    </div>
  );
}
