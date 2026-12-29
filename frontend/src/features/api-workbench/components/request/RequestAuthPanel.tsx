import { Alert, Form, Input, Radio, Select } from 'antd';
import type { CaseAuthState, CaseAuthType } from '../../../../utils/caseRequestBody';

export interface RequestAuthPanelProps {
  auth: CaseAuthState;
  onChange: (next: CaseAuthState) => void;
}

const AUTH_OPTIONS: Array<{ label: string; value: CaseAuthType }> = [
  { label: '无认证', value: 'none' },
  { label: 'Bearer Token', value: 'bearer' },
  { label: 'API Key', value: 'api_key' },
  { label: 'Basic Auth', value: 'basic' },
  { label: 'OAuth 2.0 Token', value: 'oauth2' },
];

export default function RequestAuthPanel({ auth, onChange }: RequestAuthPanelProps) {
  const update = (patch: Partial<CaseAuthState>) => onChange({ ...auth, ...patch });

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, maxWidth: 560 }}>
      <Form layout="vertical" size="small">
        <Form.Item label="认证类型" style={{ marginBottom: 12 }}>
          <Select
            value={auth.authType}
            onChange={(authType: CaseAuthType) => update({ authType })}
            options={AUTH_OPTIONS}
          />
        </Form.Item>

        {auth.authType === 'none' && (
          <div style={{ color: '#94a3b8', fontSize: 12 }}>
            不自动注入认证头，若已在 Headers 中手动配置则原样发送。
          </div>
        )}

        {(auth.authType === 'bearer' || auth.authType === 'oauth2') && (
          <>
            <Form.Item label="Token（支持 {{epToken}} 等变量）">
              <Input
                value={auth.authToken}
                onChange={(e) => update({ authToken: e.target.value })}
                placeholder="{{epToken}}"
              />
            </Form.Item>
            <Alert
              type="info"
              showIcon
              title="发送与保存时自动注入请求头：Authorization: Bearer <token>"
            />
          </>
        )}

        {auth.authType === 'api_key' && (
          <>
            <Form.Item label="键名 (Key)">
              <Input
                value={auth.authApiKeyName}
                onChange={(e) => update({ authApiKeyName: e.target.value })}
                placeholder="X-API-Key"
              />
            </Form.Item>
            <Form.Item label="键值 (Value)">
              <Input
                value={auth.authApiKeyValue}
                onChange={(e) => update({ authApiKeyValue: e.target.value })}
                placeholder="支持 {{变量}}"
              />
            </Form.Item>
            <Form.Item label="注入位置">
              <Radio.Group
                value={auth.authApiKeyIn}
                onChange={(e) => update({ authApiKeyIn: e.target.value })}
              >
                <Radio value="header">Header</Radio>
                <Radio value="query">Query Params</Radio>
              </Radio.Group>
            </Form.Item>
          </>
        )}

        {auth.authType === 'basic' && (
          <>
            <Form.Item label="用户名">
              <Input
                value={auth.authUsername}
                onChange={(e) => update({ authUsername: e.target.value })}
              />
            </Form.Item>
            <Form.Item label="密码">
              <Input.Password
                value={auth.authPassword}
                onChange={(e) => update({ authPassword: e.target.value })}
              />
            </Form.Item>
            <Alert
              type="info"
              showIcon
              title="发送与保存时自动以 UTF-8 Base64 编码注入 Authorization: Basic"
            />
          </>
        )}
      </Form>
    </div>
  );
}
