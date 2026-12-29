import { useMemo } from 'react';
import { Col, Form, Input, InputNumber, Row, Select } from 'antd';
import { buildGroupSelectOptions } from '../../../../utils/apiModules';
import type { RequestDraft } from '../../store/types';

export interface RequestSettingsPanelProps {
  draft: RequestDraft;
  allGroupPaths: string[];
  onChange: (patch: Partial<RequestDraft>) => void;
}

const COLOR_TAG_OPTIONS = [
  { label: '自动（随最近执行结果）', value: '' },
  { label: '绿色（通过）', value: 'passed' },
  { label: '蓝色（已处理）', value: 'resolved' },
  { label: '红色（失败）', value: 'failed' },
  { label: '黄色（异常）', value: 'error' },
  { label: '灰色（跳过）', value: 'skipped' },
];

export default function RequestSettingsPanel({
  draft,
  allGroupPaths,
  onChange,
}: RequestSettingsPanelProps) {
  const groupOptions = useMemo(
    () =>
      buildGroupSelectOptions(allGroupPaths, {
        includeEmpty: true,
        emptyLabel: '未分组',
      }).map((o) => ({ value: o.value, label: o.display })),
    [allGroupPaths]
  );

  return (
    <Form layout="vertical" size="small" style={{ maxWidth: 680 }}>
      <Row gutter={12}>
        <Col xs={24} md={12}>
          <Form.Item label="接口名称">
            <Input
              value={draft.title}
              onChange={(e) => onChange({ title: e.target.value })}
              placeholder="输入接口名称"
            />
          </Form.Item>
        </Col>
        <Col xs={24} md={12}>
          <Form.Item label="所属分组">
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              value={draft.group_path}
              onChange={(v) => onChange({ group_path: v || '' })}
              options={groupOptions}
              placeholder="选择或搜索分组"
            />
          </Form.Item>
        </Col>
      </Row>

      <Row gutter={12}>
        <Col xs={8}>
          <Form.Item label="请求超时 (秒)">
            <InputNumber
              min={1}
              max={1800}
              style={{ width: '100%' }}
              value={draft.timeout}
              onChange={(v) => onChange({ timeout: Number(v) || 300 })}
            />
          </Form.Item>
        </Col>
        <Col xs={8}>
          <Form.Item label="重试次数">
            <InputNumber
              min={0}
              max={5}
              style={{ width: '100%' }}
              value={draft.retryCount}
              onChange={(v) => onChange({ retryCount: Number(v) || 0 })}
            />
          </Form.Item>
        </Col>
        <Col xs={8}>
          <Form.Item label="重试间隔 (秒)">
            <InputNumber
              min={0}
              max={60}
              step={0.5}
              style={{ width: '100%' }}
              value={draft.retryInterval}
              onChange={(v) => onChange({ retryInterval: Number(v) || 0 })}
            />
          </Form.Item>
        </Col>
      </Row>

      <Row gutter={12}>
        <Col xs={24} md={12}>
          <Form.Item label="标签 (Markers)">
            <Select
              mode="tags"
              value={draft.markers}
              onChange={(markers) => onChange({ markers })}
              placeholder="输入标签后回车"
            />
          </Form.Item>
        </Col>
        <Col xs={24} md={12}>
          <Form.Item label="目录状态着色">
            <Select
              value={draft.color_tag ?? ''}
              onChange={(v) => onChange({ color_tag: v ? v : null })}
              options={COLOR_TAG_OPTIONS}
            />
          </Form.Item>
        </Col>
      </Row>

      <Form.Item label="接口说明">
        <Input.TextArea
          rows={3}
          value={draft.description}
          onChange={(e) => onChange({ description: e.target.value })}
          placeholder="记录业务背景、参数约定或注意事项"
        />
      </Form.Item>
    </Form>
  );
}
