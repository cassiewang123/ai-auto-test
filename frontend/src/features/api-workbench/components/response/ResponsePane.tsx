import { useMemo } from 'react';
import {
  Button,
  Empty,
  Space,
  Spin,
  Table,
  Tabs,
  Tooltip,
  message,
} from 'antd';
import {
  BlockOutlined,
  CopyOutlined,
  DiffOutlined,
} from '@ant-design/icons';
import { mockApi } from '../../../../services/api';
import {
  byteLength,
  formatByteSize,
  parseResponseCookies,
  renderResponseBody,
} from '../../../../utils/httpResponse';
import { copyTextToClipboard } from '../../../../utils/clipboard';
import type {
  RequestDraft,
  ResponseTabSection,
  TabRuntimeState,
  WorkbenchTab,
} from '../../store/types';
import ActualRequestTab from './ActualRequestTab';
import ExecutionConsoleTab from './ExecutionConsoleTab';
import ResponseBodyTab from './ResponseBodyTab';
import ResponseDiffView from './ResponseDiffView';

function statusTextColor(code: number): string {
  if (code >= 200 && code < 300) return '#047857';
  if (code >= 300 && code < 400) return '#1d4ed8';
  if (code >= 400 && code < 500) return '#b45309';
  return '#b91c1c';
}

function statusPhrase(code: number): string {
  if (code === 200) return 'OK';
  if (code === 201) return 'Created';
  if (code === 204) return 'No Content';
  if (code === 400) return 'Bad Request';
  if (code === 401) return 'Unauthorized';
  if (code === 403) return 'Forbidden';
  if (code === 404) return 'Not Found';
  if (code === 500) return 'Server Error';
  return '';
}

function normalizePath(rawUrl: string): string {
  try {
    if (/^https?:\/\//i.test(rawUrl)) return new URL(rawUrl).pathname;
  } catch {
    // ignore
  }
  return (rawUrl || '/mock').split('?')[0].replace(/\{\{[^}]+\}\}/g, '') || '/mock';
}

export interface ResponsePaneProps {
  tab: WorkbenchTab;
  draft: RequestDraft;
  runtime: TabRuntimeState;
  projectId?: string | null;
  onActiveSectionChange: (key: ResponseTabSection) => void;
  onToggleDiff: () => void;
  onAddAssertion: (jsonPath: string, value: unknown) => void;
  onAddExtract: (jsonPath: string, value: unknown) => void;
}

export default function ResponsePane({
  tab,
  draft,
  runtime,
  projectId,
  onActiveSectionChange,
  onToggleDiff,
  onAddAssertion,
  onAddExtract,
}: ResponsePaneProps) {
  const result = runtime.lastResult;
  const response = result?.response ?? null;

  const prettyBody = useMemo(
    () => (response ? renderResponseBody(response.body, response.text) : ''),
    [response]
  );
  const previousPrettyBody = useMemo(
    () =>
      runtime.previousResult?.response
        ? renderResponseBody(
            runtime.previousResult.response.body,
            runtime.previousResult.response.text
          )
        : '',
    [runtime.previousResult]
  );
  const cookies = useMemo(
    () => (response ? parseResponseCookies(response.headers) : []),
    [response]
  );

  if (runtime.loading) {
    return (
      <div
        className="wb-response-pane"
        style={{ alignItems: 'center', justifyContent: 'center', gap: 10 }}
      >
        <Spin />
        <span style={{ color: '#56606b', fontSize: 13 }}>正在发送请求...</span>
      </div>
    );
  }

  if (!result) {
    return (
      <div
        className="wb-response-pane"
        style={{ alignItems: 'center', justifyContent: 'center', padding: 24 }}
        data-testid="wb-response-empty"
      >
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="点击「发送」或按 ⌘/Ctrl + Enter 查看响应与断言诊断"
        />
      </div>
    );
  }

  const assertionResults = result.assertion_results ?? [];
  const passedCount = assertionResults.filter((a: any) => a.passed).length;
  const totalAssertions = assertionResults.length;
  const bodySize = byteLength(prettyBody);

  async function handleSaveAsMock() {
    if (!response) return;
    try {
      await mockApi.create({
        name: `${draft.title || '接口'} Mock`,
        method: draft.method.toUpperCase(),
        path: normalizePath(draft.url),
        status_code: response.status_code,
        response_headers: JSON.stringify({ 'Content-Type': 'application/json' }),
        response_body: prettyBody,
        delay_ms: 0,
        is_enabled: true,
        project_id: projectId || null,
      });
      message.success('已将当前响应保存为 Mock 规则');
    } catch (err: any) {
      message.error(err?.message || '保存 Mock 失败');
    }
  }

  const items = [
    {
      key: 'body',
      label: '响应体',
      children: response ? (
        runtime.diffOpen && runtime.previousResult ? (
          <ResponseDiffView
            previousText={previousPrettyBody}
            currentText={prettyBody}
          />
        ) : (
          <ResponseBodyTab
            body={response.body}
            text={response.text}
            headers={response.headers}
            onAddAssertion={onAddAssertion}
            onAddExtract={onAddExtract}
          />
        )
      ) : (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={result.error_message || '无响应体'}
        />
      ),
    },
    {
      key: 'headers',
      label: `Headers (${Object.keys(response?.headers ?? {}).length})`,
      children: response ? (
        <Table
          size="small"
          pagination={false}
          rowKey={([k]) => k}
          dataSource={Object.entries(response.headers ?? {})}
          columns={[
            {
              title: 'Header',
              width: 220,
              render: (_: unknown, entry: [string, string]) => <code>{entry[0]}</code>,
            },
            {
              title: 'Value',
              ellipsis: true,
              render: (_: unknown, entry: [string, string]) => entry[1],
            },
          ]}
        />
      ) : (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无响应头" />
      ),
    },
    {
      key: 'cookies',
      label: `Cookies (${cookies.length})`,
      children:
        cookies.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无 Set-Cookie" />
        ) : (
          <Table
            size="small"
            pagination={false}
            rowKey={(c) => `${c.name}-${c.path ?? ''}`}
            dataSource={cookies}
            columns={[
              { title: '名称', dataIndex: 'name', width: 140 },
              { title: '值', dataIndex: 'value', ellipsis: true },
              { title: 'Domain', dataIndex: 'domain', width: 140 },
              { title: 'Path', dataIndex: 'path', width: 90 },
            ]}
          />
        ),
    },
    {
      key: 'assertions',
      label: `断言结果 (${passedCount}/${totalAssertions})`,
      children: <ExecutionConsoleTab mode="assertions" result={result} />,
    },
    {
      key: 'extract',
      label: `提取变量 (${result.extracted_variables?.length ?? 0})`,
      children: <ExecutionConsoleTab mode="extract" result={result} />,
    },
    {
      key: 'actual',
      label: '实际请求',
      children: <ActualRequestTab request={result.request} />,
    },
    {
      key: 'console',
      label: '控制台',
      children: <ExecutionConsoleTab mode="console" result={result} />,
    },
  ];

  const statusLabel = response
    ? `${response.status_code}${statusPhrase(response.status_code) ? ` ${statusPhrase(response.status_code)}` : ''}`
    : result.status.toUpperCase();

  return (
    <div className="wb-response-pane" data-testid="wb-response-pane">
      <div className="wb-response-summary">
        <div className="wb-status-hero">
          <span
            className="wb-status-code"
            data-testid="wb-response-status"
            style={{ color: response ? statusTextColor(response.status_code) : '#b91c1c' }}
          >
            {statusLabel}
          </span>
          <div className="wb-status-sub">
            <span>{((response?.elapsed ?? result.duration) * 1000).toFixed(0)} ms</span>
            <span>{formatByteSize(bodySize)}</span>
            {totalAssertions > 0 && (
              <button
                type="button"
                className={`wb-pass-pill${passedCount === totalAssertions ? '' : ' is-fail'}`}
                onClick={() => onActiveSectionChange('assertions')}
              >
                {passedCount === totalAssertions ? '✓' : '×'} 断言 {passedCount}/{totalAssertions}
              </button>
            )}
          </div>
        </div>

        <Space size={4} wrap>
          {runtime.previousResult && (
            <Tooltip title="与上一次响应结果对比差异">
              <Button
                size="small"
                type={runtime.diffOpen ? 'primary' : 'default'}
                icon={<DiffOutlined />}
                onClick={onToggleDiff}
                data-testid="wb-diff-toggle-btn"
              >
                对比 Diff
              </Button>
            </Tooltip>
          )}
          {response && (
            <>
              <Button
                size="small"
                type="text"
                icon={<BlockOutlined />}
                onClick={() => void handleSaveAsMock()}
              >
                存为 Mock
              </Button>
              <Button
                size="small"
                type="text"
                icon={<CopyOutlined />}
                onClick={async () => {
                  await copyTextToClipboard(prettyBody);
                  message.success('已复制响应 Body');
                }}
              >
                复制
              </Button>
            </>
          )}
        </Space>
      </div>

      <Tabs
        size="small"
        className="wb-response-tabs"
        activeKey={tab.activeResponseTab}
        onChange={(k) => onActiveSectionChange(k as ResponseTabSection)}
        items={items}
      />

      {totalAssertions > 0 && (
        <div className="wb-summary-strip" data-testid="wb-response-assertion-summary">
          <div className="wb-summary-title">
            <span>断言与数据库校验</span>
            <button
              type="button"
              style={{
                border: 0,
                background: 'transparent',
                cursor: 'pointer',
                color: passedCount === totalAssertions ? '#047857' : '#b91c1c',
                fontWeight: 600,
                fontSize: 11.5,
                padding: 0,
              }}
              onClick={() => onActiveSectionChange('assertions')}
            >
              {passedCount === totalAssertions
                ? '全部通过'
                : `${totalAssertions - passedCount} 项未通过 · 查看`}
            </button>
          </div>
          {assertionResults.slice(0, 3).map((item: any, idx: number) => (
            <div className="wb-summary-row" key={item.id ?? `${item.assertion_type}-${idx}`}>
              <span
                className="wb-summary-badge"
                style={{ color: item.passed ? '#047857' : '#b91c1c', minWidth: 14 }}
              >
                {item.passed ? '✓' : '×'}
              </span>
              <span className="wb-summary-expr">
                {item.expression || item.assertion_type || '断言'}
                {item.operator ? ` ${item.operator}` : ''}
                {item.expected !== undefined && item.expected !== null
                  ? ` ${String(item.expected)}`
                  : ''}
              </span>
              <span className="wb-summary-val">
                实际 {item.actual !== undefined && item.actual !== null ? String(item.actual) : '-'}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
