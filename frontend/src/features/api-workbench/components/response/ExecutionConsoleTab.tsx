import { Alert, Button, Empty, Table, Tag, message } from 'antd';
import { CopyOutlined } from '@ant-design/icons';
import type { ExecutionResultData } from '../../../../services/api';
import { copyTextToClipboard } from '../../../../utils/clipboard';

export interface ExecutionConsoleTabProps {
  mode: 'assertions' | 'extract' | 'console';
  result: ExecutionResultData;
}

export default function ExecutionConsoleTab({
  mode,
  result,
}: ExecutionConsoleTabProps) {
  if (mode === 'assertions') {
    const rows = result.assertion_results ?? [];
    if (rows.length === 0) {
      return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="本次执行无断言记录" />;
    }
    return (
      <Table
        size="small"
        pagination={false}
        rowKey={(_, idx) => String(idx)}
        dataSource={rows}
        columns={[
          {
            title: '结果',
            dataIndex: 'passed',
            width: 72,
            render: (passed: boolean) => (
              <Tag color={passed ? 'green' : 'red'} style={{ margin: 0 }}>
                {passed ? '通过' : '失败'}
              </Tag>
            ),
          },
          { title: '类型', dataIndex: 'assertion_type', width: 120 },
          {
            title: '表达式',
            dataIndex: 'expression',
            ellipsis: true,
            render: (v: string) => v || '-',
          },
          { title: '操作符', dataIndex: 'operator', width: 76 },
          {
            title: '期望',
            dataIndex: 'expected',
            ellipsis: true,
            render: (v: unknown) =>
              v === undefined || v === null ? '-' : typeof v === 'object' ? JSON.stringify(v) : String(v),
          },
          {
            title: '实际',
            dataIndex: 'actual',
            ellipsis: true,
            render: (v: unknown) =>
              v === undefined || v === null ? '-' : typeof v === 'object' ? JSON.stringify(v) : String(v),
          },
          {
            title: '说明',
            dataIndex: 'message',
            ellipsis: true,
            render: (v: string) => v || '-',
          },
        ]}
      />
    );
  }

  if (mode === 'extract') {
    const rows = result.extracted_variables ?? [];
    if (rows.length === 0) {
      return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="本次未提取变量" />;
    }
    return (
      <Table
        size="small"
        pagination={false}
        rowKey={(_, idx) => String(idx)}
        dataSource={rows}
        columns={[
          {
            title: '变量名',
            dataIndex: 'name',
            width: 160,
            render: (v: string) => <code>{v}</code>,
          },
          { title: '来源', dataIndex: 'source', width: 110 },
          {
            title: '提取值',
            dataIndex: 'value',
            ellipsis: true,
            render: (v: unknown) => (
              <code>{v === null || v === undefined ? 'null' : typeof v === 'object' ? JSON.stringify(v) : String(v)}</code>
            ),
          },
          {
            title: '复制',
            width: 72,
            render: (_: unknown, r: any) => (
              <Button
                type="text"
                size="small"
                icon={<CopyOutlined />}
                onClick={async () => {
                  await copyTextToClipboard(
                    r.value === null || r.value === undefined
                      ? ''
                      : typeof r.value === 'object'
                        ? JSON.stringify(r.value)
                        : String(r.value)
                  );
                  message.success(`已复制 ${r.name}`);
                }}
              />
            ),
          },
        ]}
      />
    );
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {result.error_message && (
        <Alert type="error" showIcon title="执行错误" description={result.error_message} />
      )}

      {result.pre_script_result && (
        <div style={{ border: '1px solid #e5e7eb', borderRadius: 6, padding: 10 }}>
          <div style={{ fontWeight: 600, fontSize: 12, marginBottom: 4 }}>
            前置脚本{' '}
            <Tag color={result.pre_script_result.success ? 'green' : 'red'}>
              {result.pre_script_result.success ? '成功' : '失败'}
            </Tag>
          </div>
          {result.pre_script_result.error && (
            <div style={{ color: '#dc2626', fontSize: 12 }}>{result.pre_script_result.error}</div>
          )}
          <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap' }}>
            {result.pre_script_result.output || '(无输出)'}
          </pre>
        </div>
      )}

      {result.post_script_result && (
        <div style={{ border: '1px solid #e5e7eb', borderRadius: 6, padding: 10 }}>
          <div style={{ fontWeight: 600, fontSize: 12, marginBottom: 4 }}>
            后置脚本{' '}
            <Tag color={result.post_script_result.success ? 'green' : 'red'}>
              {result.post_script_result.success ? '成功' : '失败'}
            </Tag>
          </div>
          {result.post_script_result.error && (
            <div style={{ color: '#dc2626', fontSize: 12 }}>{result.post_script_result.error}</div>
          )}
          <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap' }}>
            {result.post_script_result.output || '(无输出)'}
          </pre>
        </div>
      )}

      {(result.retry_attempts?.length ?? 0) > 0 && (
        <Table
          size="small"
          pagination={false}
          rowKey={(r) => String(r.attempt)}
          dataSource={result.retry_attempts}
          columns={[
            { title: '重试次数', dataIndex: 'attempt', width: 90 },
            { title: '状态', dataIndex: 'status', width: 90 },
            { title: '状态码', dataIndex: 'status_code', width: 90 },
            { title: '耗时(s)', dataIndex: 'duration', width: 90 },
            { title: '错误', dataIndex: 'error', ellipsis: true },
          ]}
        />
      )}

      {!result.error_message &&
        !result.pre_script_result &&
        !result.post_script_result &&
        (result.retry_attempts?.length ?? 0) === 0 && (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无额外脚本输出或错误日志" />
        )}
    </div>
  );
}
