import { useMemo, useState } from 'react';
import { Alert, Badge, Button, Empty, Input, Space, Table, Tabs } from 'antd';
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import type { Environment, TestCase } from '../../../../types';
import type {
  RequestDraft,
  RequestTabSection,
  SessionCookieItem,
  VariableMapEntry,
  WorkbenchTab,
} from '../../store/types';
import {
  extractPathParams,
  syncParamsFromUrl,
  syncUrlFromParams,
} from '../../utils/urlParamsSync';
import KeyValueTable from '../editor/KeyValueTable';
import AssertionsPanel from './AssertionsPanel';
import PrePostHooksPanel from './PrePostHooksPanel';
import RequestAuthPanel from './RequestAuthPanel';
import RequestBodyPanel from './RequestBodyPanel';
import RequestSettingsPanel from './RequestSettingsPanel';
import RequestUrlBar from './RequestUrlBar';

const COMMON_HEADER_KEYS = [
  'Accept',
  'Authorization',
  'Cache-Control',
  'Content-Type',
  'Cookie',
  'Origin',
  'Referer',
  'User-Agent',
  'X-Request-Id',
  'X-Requested-With',
];

export interface RequestPaneProps {
  tab: WorkbenchTab;
  draft: RequestDraft;
  loading: boolean;
  saving: boolean;
  environment?: Environment | null;
  environments?: Environment[];
  availableCases: TestCase[];
  allGroupPaths: string[];
  variableNames: string[];
  variableMap: Record<string, VariableMapEntry>;
  sessionCookies?: SessionCookieItem[];
  onAddCookie?: (cookie: SessionCookieItem) => void;
  onRemoveCookie?: (name: string) => void;
  onClearCookies?: () => void;
  onDraftChange: (patch: Partial<RequestDraft>) => void;
  onActiveSectionChange: (key: RequestTabSection) => void;
  onSend: () => void;
  onCancel: () => void;
  onSave: (overrides?: { title?: string; group_path?: string; forceCreate?: boolean }) => void;
  onOpenCurlImport: () => void;
}

export default function RequestPane({
  tab,
  draft,
  loading,
  saving,
  environment,
  environments = [],
  availableCases,
  allGroupPaths,
  variableNames,
  variableMap,
  sessionCookies = [],
  onAddCookie,
  onRemoveCookie,
  onClearCookies,
  onDraftChange,
  onActiveSectionChange,
  onSend,
  onCancel,
  onSave,
  onOpenCurlImport,
}: RequestPaneProps) {
  const [newCookieName, setNewCookieName] = useState('');
  const [newCookieValue, setNewCookieValue] = useState('');
  const pathParamNames = useMemo(() => extractPathParams(draft.url), [draft.url]);
  const enabledParamsCount = draft.params.filter((r) => r.enabled && r.key.trim()).length;
  const enabledHeadersCount = draft.headers.filter((r) => r.enabled && r.key.trim()).length;
  const enabledPageVarsCount = (draft.pageVariables ?? []).filter(
    (r) => r.enabled && r.key.trim()
  ).length;

  function handleUrlChange(nextUrl: string) {
    const syncedParams = syncParamsFromUrl(nextUrl, draft.params);
    onDraftChange({ url: nextUrl, params: syncedParams });
  }

  function handleParamsChange(nextParams: RequestDraft['params']) {
    const nextUrl = syncUrlFromParams(draft.url, nextParams);
    onDraftChange({ params: nextParams, url: nextUrl });
  }

  const labelWithCount = (text: string, count: number) => (
    <span>
      {text}
      {count > 0 && (
        <span style={{ color: '#4f46e5', fontSize: 11, marginLeft: 4 }}>({count})</span>
      )}
    </span>
  );

  const items = [
    {
      key: 'params',
      label: labelWithCount('Params', enabledParamsCount),
      children: (
        <KeyValueTable
          rows={draft.params}
          onChange={handleParamsChange}
          keyPlaceholder="参数名"
          valuePlaceholder="参数值（支持 {{变量}}）"
          variableNames={variableNames}
          bulkSeparator="="
          addButtonText="添加 Query 参数"
          data-testid="wb-params-table"
        />
      ),
    },
    ...(pathParamNames.length > 0
      ? [
          {
            key: 'path',
            label: labelWithCount('Path', pathParamNames.length),
            children: (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8, maxWidth: 520 }}>
                <div style={{ fontSize: 12, color: '#64748b' }}>
                  已从 URL 自动识别以下路径参数，填写后调试时优先替换：
                </div>
                {pathParamNames.map((name) => (
                  <div
                    key={name}
                    style={{
                      display: 'grid',
                      gridTemplateColumns: '140px minmax(0, 1fr)',
                      gap: 8,
                      alignItems: 'center',
                    }}
                  >
                    <code>:{name}</code>
                    <Input
                      size="small"
                      value={draft.pathParams[name] ?? ''}
                      onChange={(e) =>
                        onDraftChange({
                          pathParams: { ...draft.pathParams, [name]: e.target.value },
                        })
                      }
                      placeholder={`输入 ${name} 的调试值`}
                    />
                  </div>
                ))}
              </div>
            ),
          },
        ]
      : []),
    {
      key: 'headers',
      label: labelWithCount('Headers', enabledHeadersCount),
      children: (
        <KeyValueTable
          rows={draft.headers}
          onChange={(headers) => onDraftChange({ headers })}
          keyPlaceholder="Header 名"
          valuePlaceholder="Header 值（支持 {{变量}}）"
          keySuggestions={COMMON_HEADER_KEYS}
          variableNames={variableNames}
          bulkSeparator=":"
          addButtonText="添加 Header"
          data-testid="wb-headers-table"
        />
      ),
    },
    {
      key: 'body',
      label: (
        <Badge dot={draft.bodyMode !== 'none'} offset={[6, 0]} color="#4f46e5">
          Body
        </Badge>
      ),
      children: (
        <RequestBodyPanel
          draft={draft}
          variableNames={variableNames}
          variableMap={variableMap}
          onChange={onDraftChange}
        />
      ),
    },
    {
      key: 'auth',
      label: (
        <Badge dot={draft.auth.authType !== 'none'} offset={[6, 0]} color="#059669">
          Auth
        </Badge>
      ),
      children: (
        <RequestAuthPanel
          auth={draft.auth}
          onChange={(auth) => onDraftChange({ auth })}
        />
      ),
    },
    {
      key: 'variables',
      label: labelWithCount('临时变量', enabledPageVarsCount),
      children: (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <Alert
            type="info"
            showIcon
            title="本页临时变量仅在当前调试请求中生效，用于覆盖同名环境变量，不会修改环境配置。"
          />
          <KeyValueTable
            rows={draft.pageVariables ?? []}
            onChange={(pageVariables) => onDraftChange({ pageVariables })}
            keyPlaceholder="变量名"
            valuePlaceholder="覆盖值"
            variableNames={variableNames}
            bulkSeparator="="
            addButtonText="添加临时变量"
            data-testid="wb-page-vars-table"
          />
        </div>
      ),
    },
    {
      key: 'cookies',
      label: labelWithCount('Cookie', sessionCookies.length),
      children: (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }} data-testid="wb-cookie-panel">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
            <Space size={6} wrap>
              <Input
                size="small"
                placeholder="Cookie 名称"
                value={newCookieName}
                onChange={(e) => setNewCookieName(e.target.value)}
                style={{ width: 150 }}
                data-testid="wb-cookie-name-input"
              />
              <Input
                size="small"
                placeholder="Cookie 值"
                value={newCookieValue}
                onChange={(e) => setNewCookieValue(e.target.value)}
                style={{ width: 200 }}
                data-testid="wb-cookie-value-input"
              />
              <Button
                size="small"
                icon={<PlusOutlined />}
                disabled={!newCookieName.trim()}
                data-testid="wb-cookie-add-btn"
                onClick={() => {
                  onAddCookie?.({ name: newCookieName.trim(), value: newCookieValue });
                  setNewCookieName('');
                  setNewCookieValue('');
                }}
              >
                添加 Cookie
              </Button>
            </Space>
            {sessionCookies.length > 0 && onClearCookies && (
              <Button size="small" danger icon={<DeleteOutlined />} onClick={onClearCookies}>
                清空会话 Cookie
              </Button>
            )}
          </div>

          {sessionCookies.length === 0 ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description="暂无会话 Cookie，发送请求后会自动捕获 Set-Cookie，也可手动添加"
            />
          ) : (
            <Table
              size="small"
              pagination={false}
              rowKey={(c) => c.name}
              dataSource={sessionCookies}
              columns={[
                { title: '名称', dataIndex: 'name', width: 160, render: (v: string) => <code>{v}</code> },
                { title: '值', dataIndex: 'value', ellipsis: true, render: (v: string) => <code>{v}</code> },
                { title: 'Domain', dataIndex: 'domain', width: 150, render: (v?: string) => v || '-' },
                { title: 'Path', dataIndex: 'path', width: 100, render: (v?: string) => v || '-' },
                {
                  title: '',
                  width: 48,
                  render: (_: unknown, c: SessionCookieItem) => (
                    <Button
                      type="text"
                      size="small"
                      danger
                      icon={<DeleteOutlined />}
                      onClick={() => onRemoveCookie?.(c.name)}
                    />
                  ),
                },
              ]}
            />
          )}
        </div>
      ),
    },
    {
      key: 'hooks',
      label: labelWithCount(
        '前置/脚本',
        draft.preRequests.length +
          (draft.preScript.trim() ? 1 : 0) +
          (draft.postScript.trim() ? 1 : 0)
      ),
      children: (
        <PrePostHooksPanel
          mode="hooks"
          draft={draft}
          availableCases={availableCases}
          variableMap={variableMap}
          onChange={onDraftChange}
        />
      ),
    },
    {
      key: 'extract',
      label: labelWithCount('提取', draft.extractRules.length),
      children: (
        <PrePostHooksPanel
          mode="extract"
          draft={draft}
          availableCases={availableCases}
          variableMap={variableMap}
          onChange={onDraftChange}
        />
      ),
    },
    {
      key: 'assertions',
      label: labelWithCount('断言', draft.assertions.length),
      children: (
        <AssertionsPanel
          caseId={tab.caseId}
          environmentId={environment?.id}
          environments={environments}
          assertions={draft.assertions}
          onChange={(assertions) => onDraftChange({ assertions })}
        />
      ),
    },
    {
      key: 'settings',
      label: '设置',
      children: (
        <RequestSettingsPanel
          draft={draft}
          allGroupPaths={allGroupPaths}
          onChange={onDraftChange}
        />
      ),
    },
  ];

  return (
    <div className="wb-request-pane" data-testid="wb-request-pane">
      <RequestUrlBar
        tab={tab}
        draft={draft}
        loading={loading}
        saving={saving}
        environment={environment}
        variableNames={variableNames}
        variableMap={variableMap}
        allGroupPaths={allGroupPaths}
        onMethodChange={(method) => onDraftChange({ method })}
        onUrlChange={handleUrlChange}
        onSend={onSend}
        onCancel={onCancel}
        onSave={onSave}
        onOpenCurlImport={onOpenCurlImport}
      />
      <Tabs
        size="small"
        className="wb-request-tabs"
        activeKey={tab.activeRequestTab}
        onChange={(key) => onActiveSectionChange(key as RequestTabSection)}
        items={items}
      />
    </div>
  );
}
