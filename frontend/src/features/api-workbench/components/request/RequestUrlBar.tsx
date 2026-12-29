import { useMemo, useState } from 'react';
import {
  Button,
  Dropdown,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Tag,
  Tooltip,
  message,
} from 'antd';
import {
  CopyOutlined,
  DownOutlined,
  ImportOutlined,
  SaveOutlined,
  SendOutlined,
  StopOutlined,
} from '@ant-design/icons';
import { copyTextToClipboard } from '../../../../utils/clipboard';
import { buildGroupSelectOptions } from '../../../../utils/apiModules';
import { toCurl } from '../../../../utils/tools/curl';
import type { Environment } from '../../../../types';
import type { RequestDraft, VariableMapEntry, WorkbenchTab } from '../../store/types';
import { buildPreviewRequestFromDraft } from '../../utils/draftMapper';
import VariableUrlInput from '../editor/VariableUrlInput';
import { METHOD_TEXT_COLOR } from '../tabs/RequestTabBar';

const METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'];

export interface RequestUrlBarProps {
  tab: WorkbenchTab;
  draft: RequestDraft;
  loading: boolean;
  saving: boolean;
  environment?: Environment | null;
  variableNames: string[];
  variableMap: Record<string, VariableMapEntry>;
  allGroupPaths: string[];
  onMethodChange: (method: string) => void;
  onUrlChange: (url: string) => void;
  onSend: () => void;
  onCancel: () => void;
  onSave: (overrides?: { title?: string; group_path?: string; forceCreate?: boolean }) => void;
  onOpenCurlImport: () => void;
}

export default function RequestUrlBar({
  tab,
  draft,
  loading,
  saving,
  environment,
  variableNames,
  variableMap,
  allGroupPaths,
  onMethodChange,
  onUrlChange,
  onSend,
  onCancel,
  onSave,
  onOpenCurlImport,
}: RequestUrlBarProps) {
  const [saveModal, setSaveModal] = useState<{ forceCreate: boolean } | null>(null);
  const [saveForm] = Form.useForm();

  const groupOptions = useMemo(
    () =>
      buildGroupSelectOptions(allGroupPaths, {
        includeEmpty: true,
        emptyLabel: '未分组',
      }).map((o) => ({ value: o.value, label: o.display })),
    [allGroupPaths]
  );

  const previewUrl = useMemo(() => {
    const resolved = buildPreviewRequestFromDraft(
      draft,
      (name) => (variableMap[name]?.referenceable ? variableMap[name].value : undefined),
      environment?.base_url
    );
    return resolved.url;
  }, [draft, environment?.base_url, variableMap]);

  function openSaveAsModal(forceCreate: boolean) {
    saveForm.resetFields();
    saveForm.setFieldsValue({
      title: forceCreate ? `${draft.title || '接口'} (副本)` : draft.title || '',
      group_path: draft.group_path || '',
    });
    setSaveModal({ forceCreate });
  }

  function handleSaveClick() {
    if (tab.kind === 'draft' || !tab.caseId) {
      openSaveAsModal(false);
    } else {
      onSave();
    }
  }

  async function handleCopyCurl() {
    try {
      const preview = buildPreviewRequestFromDraft(
        draft,
        (name) => (variableMap[name]?.referenceable ? variableMap[name].value : undefined),
        environment?.base_url
      );
      await copyTextToClipboard(
        toCurl({
          method: preview.method,
          url: preview.url,
          headers: preview.headers,
          params: preview.params,
          body: preview.body,
        })
      );
      message.success('已复制 cURL 命令');
    } catch (err: any) {
      message.error(err?.message || '复制失败');
    }
  }

  return (
    <>
      <div className="wb-url-bar" data-testid="wb-url-bar">
        <Select
          value={draft.method}
          onChange={onMethodChange}
          style={{ width: 108, flex: 'none' }}
          data-testid="wb-method-select"
          options={METHODS.map((m) => ({
            value: m,
            label: (
              <span style={{ color: METHOD_TEXT_COLOR[m], fontWeight: 700, fontSize: 12 }}>
                {m}
              </span>
            ),
          }))}
        />

        <VariableUrlInput
          value={draft.url}
          onChange={onUrlChange}
          variableNames={variableNames}
          variableMap={variableMap}
          envBaseUrl={environment?.base_url}
          onPressEnter={onSend}
          data-testid="wb-url-input"
        />

        <Space size={6} style={{ flex: 'none' }}>
          {loading ? (
            <Button
              danger
              type="primary"
              icon={<StopOutlined />}
              onClick={onCancel}
              data-testid="wb-cancel-btn"
            >
              取消
            </Button>
          ) : (
            <Button
              type="primary"
              icon={<SendOutlined />}
              onClick={onSend}
              data-testid="wb-send-btn"
            >
              发送
            </Button>
          )}

          <Tooltip title={tab.kind === 'draft' ? '保存到接口目录 (⌘S)' : '保存修改 (⌘S)'}>
            <Button
              type={tab.isDirty ? 'primary' : 'default'}
              ghost={tab.isDirty}
              icon={<SaveOutlined />}
              loading={saving}
              onClick={handleSaveClick}
              data-testid="wb-save-btn"
            >
              {tab.kind === 'draft' ? '保存为接口' : '保存'}
            </Button>
          </Tooltip>

          <Dropdown
            trigger={['click']}
            menu={{
              items: [
                {
                  key: 'save-as',
                  icon: <SaveOutlined />,
                  label: '另存为新接口',
                  onClick: () => openSaveAsModal(true),
                },
                {
                  key: 'copy-curl',
                  icon: <CopyOutlined />,
                  label: '复制为 cURL',
                  onClick: () => void handleCopyCurl(),
                },
                {
                  key: 'import-curl',
                  icon: <ImportOutlined />,
                  label: '导入 cURL 覆盖当前请求',
                  onClick: onOpenCurlImport,
                },
              ],
            }}
          >
            <Button icon={<DownOutlined />} aria-label="更多操作" />
          </Dropdown>
        </Space>
      </div>

      <div className="wb-url-preview-hint">
        <Tag
          color={environment ? 'blue' : 'default'}
          style={{ margin: 0, fontSize: 11, flex: 'none' }}
        >
          {environment ? environment.name : '未选环境'}
        </Tag>
        {previewUrl && (
          <Tooltip title={`实际预览 URL: ${previewUrl}`}>
            <code>{previewUrl}</code>
          </Tooltip>
        )}
      </div>

      <Modal
        title={saveModal?.forceCreate ? '另存为新接口' : '保存到接口目录'}
        open={Boolean(saveModal)}
        onCancel={() => setSaveModal(null)}
        onOk={async () => {
          const vals = await saveForm.validateFields();
          onSave({
            title: String(vals.title || '').trim(),
            group_path: vals.group_path || '',
            forceCreate: saveModal?.forceCreate,
          });
          setSaveModal(null);
        }}
        okText="保存"
        cancelText="取消"
        destroyOnHidden
      >
        <Form form={saveForm} layout="vertical">
          <Form.Item
            name="title"
            label="接口名称"
            rules={[{ required: true, message: '请输入接口名称' }]}
          >
            <Input placeholder="例如：创建订单" autoFocus />
          </Form.Item>
          <Form.Item name="group_path" label="所属分组">
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              options={groupOptions}
              placeholder="选择分组（可留空）"
            />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
