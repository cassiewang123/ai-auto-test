import { useMemo, useState } from 'react';
import { Alert, Button, Dropdown, Empty, Input, Space, Table } from 'antd';
import { DeleteOutlined, DownOutlined, PlusOutlined } from '@ant-design/icons';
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

const SECONDARY_TAB_KEYS = new Set<RequestTabSection>([
  'auth',
  'variables',
  'cookies',
  'hooks',
  'settings',
]);

const SECONDARY_TAB_LABELS: Record<string, string> = {
  auth: 'Auth',
  variables: '临时变量',
  cookies: 'Cookie',
  hooks: '前置/脚本',
  settings: '设置',
};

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
  const hooksCount =
    draft.preRequests.length +
    (draft.preScript.trim() ? 1 : 0) +
    (draft.postScript.trim() ? 1 : 0);

  function handleUrlChange(nextUrl: string) {
    const syncedParams = syncParamsFromUrl(nextUrl, draft.params);
    onDraftChange({ url: nextUrl, params: syncedParams });
  }

  function handleParamsChange(nextParams: RequestDraft['params']) {
    const nextUrl = syncUrlFromParams(draft.url, nextParams);
    onDraftChange({ params: nextParams, url: nextUrl });
  }

  const primaryTabs: Array<{
    key: RequestTabSection;
    label: string;
    count?: number;
    dot?: boolean;
  }> = [
    { key: 'params', label: 'Params', count: enabledParamsCount },
    ...(pathParamNames.length > 0
      ? [{ key: 'path' as RequestTabSection, label: 'Path', count: pathParamNames.length }]
      : []),
    { key: 'body', label: 'Body', dot: draft.bodyMode !== 'none' },
    { key: 'headers', label: 'Headers', count: enabledHeadersCount },
    { key: 'assertions', label: '断言', count: draft.assertions.length },
    { key: 'extract', label: '提取', count: draft.extractRules.length },
  ];

  const secondaryCount =
    (draft.auth.authType !== 'none' ? 1 : 0) +
    (enabledPageVarsCount > 0 ? 1 : 0) +
    (sessionCookies.length > 0 ? 1 : 0) +
    (hooksCount > 0 ? 1 : 0);

  const isSecondaryActive = SECONDARY_TAB_KEYS.has(tab.activeRequestTab);
  const moreLabel = isSecondaryActive
    ? SECONDARY_TAB_LABELS[tab.activeRequestTab] || '更多配置'
    : '更多配置';

  const secondaryMenuItems = [
    {
      key: 'auth',
      label: draft.auth.authType !== 'none' ? `Auth（${draft.auth.authType.toUpperCase()}）` : 'Auth 鉴权',
      onClick: () => onActiveSectionChange('auth'),
    },
    {
      key: 'hooks',
      label: hooksCount > 0 ? `前置/脚本（${hooksCount}）` : '前置/脚本',
      onClick: () => onActiveSectionChange('hooks'),
    },
    {
      key: 'cookies',
      label: sessionCookies.length > 0 ? `Cookie（${sessionCookies.length}）` : 'Cookie 会话',
      onClick: () => onActiveSectionChange('cookies'),
    },
    {
      key: 'variables',
      label: enabledPageVarsCount > 0 ? `临时变量（${enabledPageVarsCount}）` : '临时变量',
      onClick: () => onActiveSectionChange('variables'),
    },
    { type: 'divider' as const },
    {
      key: 'settings',
      label: '设置（分组 / 超时 / 重试）',
      onClick: () => onActiveSectionChange('settings'),
    },
  ];

  function renderActiveBody() {
    switch (tab.activeRequestTab) {
      case 'params':
        return (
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
        );
      case 'path':
        return (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, maxWidth: 520 }}>
            <div style={{ fontSize: 12, color: '#56606b' }}>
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
        );
      case 'headers':
        return (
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
        );
      case 'body':
        return (
          <RequestBodyPanel
            draft={draft}
            variableNames={variableNames}
            variableMap={variableMap}
            onChange={onDraftChange}
          />
        );
      case 'auth':
        return (
          <RequestAuthPanel
            auth={draft.auth}
            onChange={(auth) => onDraftChange({ auth })}
          />
        );
      case 'variables':
        return (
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
        );
      case 'cookies':
        return (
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
        );
      case 'hooks':
        return (
          <PrePostHooksPanel
            mode="hooks"
            draft={draft}
            availableCases={availableCases}
            variableMap={variableMap}
            onChange={onDraftChange}
          />
        );
      case 'extract':
        return (
          <PrePostHooksPanel
            mode="extract"
            draft={draft}
            availableCases={availableCases}
            variableMap={variableMap}
            onChange={onDraftChange}
          />
        );
      case 'assertions':
        return (
          <AssertionsPanel
            caseId={tab.caseId}
            environmentId={environment?.id}
            environments={environments}
            assertions={draft.assertions}
            onChange={(assertions) => onDraftChange({ assertions })}
          />
        );
      case 'settings':
        return (
          <RequestSettingsPanel
            draft={draft}
            allGroupPaths={allGroupPaths}
            onChange={onDraftChange}
          />
        );
      default:
        return null;
    }
  }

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

      <div className="wb-proof-tabs-bar" role="tablist" aria-label="请求配置">
        {primaryTabs.map((item) => {
          const isActive = tab.activeRequestTab === item.key;
          return (
            <button
              key={item.key}
              type="button"
              role="tab"
              aria-selected={isActive}
              className={`wb-proof-tab${isActive ? ' is-active' : ''}`}
              data-testid={`wb-req-tab-${item.key}`}
              onClick={() => onActiveSectionChange(item.key)}
            >
              <span>{item.label}</span>
              {typeof item.count === 'number' && item.count > 0 && (
                <span className="wb-tab-count-pill">{item.count}</span>
              )}
              {item.dot && <span className="wb-proof-tab-dot" aria-hidden="true" />}
            </button>
          );
        })}

        <Dropdown trigger={['click']} menu={{ items: secondaryMenuItems }}>
          <button
            type="button"
            className={`wb-proof-tab-more${isSecondaryActive ? ' is-active' : ''}`}
            data-testid="wb-request-more-tabs"
          >
            <span>{moreLabel}</span>
            {secondaryCount > 0 && !isSecondaryActive && (
              <span className="wb-tab-count-pill">{secondaryCount}</span>
            )}
            <DownOutlined style={{ fontSize: 10 }} />
          </button>
        </Dropdown>
      </div>

      <div className="wb-request-tab-body">{renderActiveBody()}</div>

      <div className="wb-summary-strip" data-testid="wb-request-context-summary">
        <div className="wb-summary-title">
          <span>请求上下文摘要</span>
          <span style={{ color: '#0f766e', fontWeight: 500 }}>超时 {draft.timeout}s</span>
        </div>
        <div className="wb-context-chips">
          <button
            type="button"
            className={`wb-context-chip${draft.auth.authType !== 'none' ? ' is-highlight' : ''}`}
            onClick={() => onActiveSectionChange('auth')}
          >
            鉴权：{draft.auth.authType === 'none' ? '无' : draft.auth.authType.toUpperCase()}
          </button>
          <button
            type="button"
            className={`wb-context-chip${hooksCount > 0 ? ' is-highlight' : ''}`}
            onClick={() => onActiveSectionChange('hooks')}
          >
            前置/脚本：{hooksCount}
          </button>
          <button
            type="button"
            className={`wb-context-chip${sessionCookies.length > 0 ? ' is-highlight' : ''}`}
            onClick={() => onActiveSectionChange('cookies')}
          >
            会话 Cookie：{sessionCookies.length}
          </button>
          <button
            type="button"
            className={`wb-context-chip${enabledPageVarsCount > 0 ? ' is-highlight' : ''}`}
            onClick={() => onActiveSectionChange('variables')}
          >
            临时变量：{enabledPageVarsCount}
          </button>
          <button
            type="button"
            className="wb-context-chip"
            onClick={() => onActiveSectionChange('settings')}
          >
            重试：{draft.retryCount} 次
          </button>
        </div>
      </div>
    </div>
  );
}
