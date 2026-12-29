import { useState } from 'react';
import {
  Badge,
  Button,
  Dropdown,
  Form,
  Input,
  Modal,
  Segmented,
  Space,
  Tooltip,
  message,
} from 'antd';
import {
  FolderAddOutlined,
  ImportOutlined,
  PlusOutlined,
  ThunderboltOutlined,
  UnorderedListOutlined,
  ApiOutlined,
} from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { projectApi } from '../../../services/api';
import { STATUS_META, type StatusCounts } from '../utils/caseStatus';

export type WorkspaceViewMode = 'workbench' | 'table' | 'import';

export interface WorkbenchTopBarProps {
  viewMode: WorkspaceViewMode;
  onViewModeChange: (mode: WorkspaceViewMode) => void;
  statusCounts: StatusCounts;
  statusFilter: string | null;
  onStatusFilterChange: (status: string | null) => void;
  totalCount: number;
  onNewCase: () => void;
  onOpenBatchExecute: () => void;
  onImportCurl: () => void;
  onOpenImportCenter?: () => void;
  onProjectCreated?: (projectId: string) => void;
}

const STATUS_CHIPS: Array<{ key: keyof StatusCounts; label: string; color?: string }> = [
  { key: 'all', label: '全部' },
  { key: 'passed', label: '通过', color: STATUS_META.passed.color },
  { key: 'failed', label: '失败', color: STATUS_META.failed.color },
  { key: 'error', label: '错误', color: STATUS_META.error.color },
  { key: 'resolved', label: '已处理', color: STATUS_META.resolved.color },
  { key: 'none', label: '未执行', color: STATUS_META.none.color },
];

export default function WorkbenchTopBar({
  viewMode,
  onViewModeChange,
  statusCounts,
  statusFilter,
  onStatusFilterChange,
  totalCount,
  onNewCase,
  onOpenBatchExecute,
  onImportCurl,
  onOpenImportCenter,
  onProjectCreated,
}: WorkbenchTopBarProps) {
  const navigate = useNavigate();
  const [projectModalOpen, setProjectModalOpen] = useState(false);
  const [creatingProject, setCreatingProject] = useState(false);
  const [projectForm] = Form.useForm();

  async function handleCreateProject() {
    try {
      const values = await projectForm.validateFields();
      setCreatingProject(true);
      const res = await projectApi.create({
        name: String(values.name || '').trim(),
        base_url: String(values.base_url || '').trim() || undefined,
        description: String(values.description || '').trim() || undefined,
      });
      message.success('项目已创建');
      setProjectModalOpen(false);
      projectForm.resetFields();
      if (res.data?.id) {
        onProjectCreated?.(res.data.id);
      }
    } catch (err: any) {
      if (err?.errorFields) return;
      message.error(err?.message || '创建项目失败');
    } finally {
      setCreatingProject(false);
    }
  }

  return (
    <>
      <div className="wb-topbar" data-testid="wb-topbar">
        <div className="wb-topbar-left">
          <Segmented
            size="small"
            value={viewMode}
            onChange={(val) => onViewModeChange(val as WorkspaceViewMode)}
            options={[
              { label: '调试工作台', value: 'workbench', icon: <ApiOutlined /> },
              { label: '列表视图', value: 'table', icon: <UnorderedListOutlined /> },
              { label: '接口导入', value: 'import', icon: <ImportOutlined /> },
            ]}
            data-testid="wb-view-mode-segmented"
          />

          <div className="wb-status-chips" role="group" aria-label="按状态快速筛选">
            {STATUS_CHIPS.map((chip) => {
              const count = statusCounts[chip.key];
              const active =
                chip.key === 'all' ? !statusFilter : statusFilter === chip.key;
              return (
                <button
                  key={chip.key}
                  type="button"
                  className={`wb-status-chip${active ? ' is-active' : ''}`}
                  data-testid={`wb-status-chip-${chip.key}`}
                  onClick={() =>
                    onStatusFilterChange(
                      chip.key === 'all'
                        ? null
                        : statusFilter === chip.key
                          ? null
                          : chip.key
                    )
                  }
                >
                  {chip.color && <Badge color={chip.color} />}
                  <span>{chip.label}</span>
                  <span className="wb-status-chip-count">{count}</span>
                </button>
              );
            })}
          </div>
        </div>

        <Space size={6} wrap className="wb-topbar-right">
          <Button
            size="small"
            type="primary"
            icon={<PlusOutlined />}
            onClick={onNewCase}
            data-testid="wb-topbar-new-case"
          >
            新建接口
          </Button>
          <Button
            size="small"
            icon={<ThunderboltOutlined />}
            disabled={totalCount === 0}
            onClick={onOpenBatchExecute}
            data-testid="wb-topbar-batch-run"
          >
            批量执行
          </Button>
          <Dropdown
            trigger={['click']}
            menu={{
              items: [
                {
                  key: 'curl',
                  icon: <ImportOutlined />,
                  label: '导入 cURL',
                  onClick: onImportCurl,
                },
                {
                  key: 'import-center',
                  icon: <ImportOutlined />,
                  label: '批量导入（OpenAPI / Postman / HAR / 文档）',
                  onClick: () =>
                    onOpenImportCenter ? onOpenImportCenter() : navigate('/import'),
                },
              ],
            }}
          >
            <Button size="small" icon={<ImportOutlined />}>
              导入
            </Button>
          </Dropdown>
          <Tooltip title="新建项目">
            <Button
              size="small"
              icon={<FolderAddOutlined />}
              onClick={() => {
                projectForm.resetFields();
                setProjectModalOpen(true);
              }}
              data-testid="wb-topbar-new-project"
            >
              新建项目
            </Button>
          </Tooltip>
        </Space>
      </div>

      <Modal
        title="新建项目"
        open={projectModalOpen}
        onCancel={() => setProjectModalOpen(false)}
        onOk={() => void handleCreateProject()}
        confirmLoading={creatingProject}
        okText="创建"
        cancelText="取消"
        destroyOnHidden
      >
        <Form form={projectForm} layout="vertical">
          <Form.Item
            name="name"
            label="项目名称"
            rules={[{ required: true, message: '请输入项目名称' }]}
          >
            <Input placeholder="例如：综合服务平台" autoFocus />
          </Form.Item>
          <Form.Item name="base_url" label="默认 Base URL（可选）">
            <Input placeholder="http://192.168.120.82:9002/swgdimapgateway" />
          </Form.Item>
          <Form.Item name="description" label="描述（可选）">
            <Input.TextArea rows={2} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
