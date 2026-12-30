import { useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Checkbox,
  Input,
  InputNumber,
  Modal,
  Progress,
  Select,
  Space,
  Table,
  Tag,
  message,
} from 'antd';
import {
  ExperimentOutlined,
  SearchOutlined,
  StopOutlined,
} from '@ant-design/icons';
import {
  aiApi,
  apiCaseRecordApi,
} from '../../../../services/api';
import {
  buildGroupSelectOptions,
  isUnderGroup,
  normalizeGroupPath,
} from '../../../../utils/apiModules';
import type { TestCase } from '../../../../types';
import { METHOD_TEXT_COLOR } from '../tabs/RequestTabBar';

export interface BatchGenerateCasesModalProps {
  open: boolean;
  onClose: () => void;
  projectId?: string | null;
  cases: TestCase[];
  allGroupPaths: string[];
  initialSelectedIds?: string[];
  onImported?: () => void;
  onOpenCaseLibrary?: () => void;
}

const CASE_TYPE_OPTIONS = [
  { label: '正常', value: 'normal' },
  { label: '异常', value: 'exception' },
  { label: '边界', value: 'boundary' },
  { label: '权限', value: 'permission' },
];

const COUNT_PRESETS = [3, 5, 10, 15];

function parseCaseBody(tc: TestCase): unknown {
  if (tc.body === undefined || tc.body === null) return undefined;
  if (typeof tc.body === 'string' && tc.body.trim()) {
    try {
      return JSON.parse(tc.body);
    } catch {
      return tc.body;
    }
  }
  return tc.body;
}

export default function BatchGenerateCasesModal({
  open,
  onClose,
  projectId,
  cases,
  allGroupPaths,
  initialSelectedIds,
  onImported,
  onOpenCaseLibrary,
}: BatchGenerateCasesModalProps) {
  const [groupFilter, setGroupFilter] = useState<string>('__all__');
  const [keyword, setKeyword] = useState('');
  const [selectedIds, setSelectedIds] = useState<string[]>(
    () => initialSelectedIds ?? []
  );
  const [maxCasesPerApi, setMaxCasesPerApi] = useState<number>(5);
  const [caseTypes, setCaseTypes] = useState<string[]>([
    'normal',
    'exception',
    'boundary',
  ]);
  const [autoImport, setAutoImport] = useState(true);

  const [generating, setGenerating] = useState(false);
  const [progressDone, setProgressDone] = useState(0);
  const [progressTotal, setProgressTotal] = useState(0);
  const [currentTitle, setCurrentTitle] = useState('');
  const [failedCount, setFailedCount] = useState(0);
  const [importedCount, setImportedCount] = useState<number | null>(null);
  const [previewCases, setPreviewCases] = useState<any[]>([]);
  const [selectedPreviewKeys, setSelectedPreviewKeys] = useState<React.Key[]>([]);
  const [importing, setImporting] = useState(false);
  const abortRef = useRef(false);

  const groupOptions = useMemo(
    () => [
      { value: '__all__', label: '全部分组' },
      ...buildGroupSelectOptions(allGroupPaths, {
        includeEmpty: true,
        emptyLabel: '未分组',
      }).map((o) => ({ value: o.value, label: o.display })),
    ],
    [allGroupPaths]
  );

  const filteredCases = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return cases.filter((tc) => {
      if (groupFilter !== '__all__') {
        if (groupFilter === '' && normalizeGroupPath(tc.group_path)) return false;
        if (groupFilter !== '' && !isUnderGroup(tc.group_path, groupFilter)) {
          return false;
        }
      }
      if (kw) {
        const hay = `${tc.title} ${tc.url} ${tc.group_path || ''}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [cases, groupFilter, keyword]);

  const selectedCases = useMemo(() => {
    const idSet = new Set(selectedIds);
    return cases.filter((tc) => idSet.has(tc.id));
  }, [cases, selectedIds]);

  async function handleStartGenerate() {
    if (selectedCases.length === 0) {
      message.warning('请先选择至少一个接口');
      return;
    }
    abortRef.current = false;
    setGenerating(true);
    setProgressDone(0);
    setProgressTotal(selectedCases.length);
    setFailedCount(0);
    setImportedCount(null);
    setPreviewCases([]);
    setSelectedPreviewKeys([]);

    const collected: any[] = [];
    let failed = 0;

    for (let i = 0; i < selectedCases.length; i += 1) {
      if (abortRef.current) break;
      const tc = selectedCases[i];
      setCurrentTitle(tc.title);
      try {
        const res = await aiApi.generateTestCases({
          source_type: 'interface',
          source_data: {
            name: tc.title,
            title: tc.title,
            method: tc.method,
            url: tc.url,
            headers: tc.headers ?? {},
            params: tc.params ?? {},
            body: parseCaseBody(tc),
          },
          options: {
            max_cases: maxCasesPerApi,
            case_types: caseTypes.length > 0 ? caseTypes : undefined,
          },
        });
        const generated = Array.isArray(res.data?.cases) ? res.data.cases : [];
        const groupPath = normalizeGroupPath(tc.group_path) || undefined;
        generated.forEach((item: any, idx: number) => {
          collected.push({
            ...item,
            __previewKey: `${tc.id}::${i}::${idx}`,
            interface_name: tc.title,
            group_path: groupPath,
            project_id: projectId || undefined,
          });
        });
      } catch {
        failed += 1;
        setFailedCount(failed);
      }
      setProgressDone(i + 1);
    }

    setGenerating(false);
    setCurrentTitle('');

    if (collected.length === 0) {
      if (abortRef.current) {
        message.info('已停止生成');
      } else {
        message.warning('未生成任何用例');
      }
      return;
    }

    if (autoImport) {
      setImporting(true);
      try {
        const payloadCases = collected.map(({ __previewKey: _k, ...rest }) => rest);
        const importRes = await apiCaseRecordApi.bulkImport({
          cases: payloadCases,
          project_id: projectId || null,
        });
        const created = importRes.data?.created_count ?? payloadCases.length;
        setImportedCount(created);
        message.success(
          `批量生成完成，已导入 ${created} 条用例${failed ? `（${failed} 个接口失败）` : ''}`
        );
        onImported?.();
      } catch (err: any) {
        setPreviewCases(collected);
        setSelectedPreviewKeys(collected.map((c) => c.__previewKey));
        message.error(err?.message || '自动导入失败，请手动勾选导入');
      } finally {
        setImporting(false);
      }
    } else {
      setPreviewCases(collected);
      setSelectedPreviewKeys(collected.map((c) => c.__previewKey));
      message.success(`已生成 ${collected.length} 条预览用例，请确认后导入`);
    }
  }

  async function handleImportPreview() {
    const keySet = new Set(selectedPreviewKeys.map(String));
    const chosen = previewCases
      .filter((c) => keySet.has(c.__previewKey))
      .map(({ __previewKey: _k, ...rest }) => rest);
    if (chosen.length === 0) {
      message.warning('请先勾选要导入的用例');
      return;
    }
    setImporting(true);
    try {
      const importRes = await apiCaseRecordApi.bulkImport({
        cases: chosen,
        project_id: projectId || null,
      });
      const created = importRes.data?.created_count ?? chosen.length;
      setImportedCount(created);
      setPreviewCases([]);
      setSelectedPreviewKeys([]);
      message.success(`已导入 ${created} 条用例`);
      onImported?.();
    } catch (err: any) {
      message.error(err?.message || '导入用例失败');
    } finally {
      setImporting(false);
    }
  }

  const percent =
    progressTotal > 0 ? Math.round((progressDone / progressTotal) * 100) : 0;

  return (
    <Modal
      title="批量生成接口用例"
      open={open}
      onCancel={() => {
        if (generating) {
          abortRef.current = true;
        }
        onClose();
      }}
      width={860}
      destroyOnHidden
      footer={
        <Space>
          {onOpenCaseLibrary && importedCount !== null && (
            <Button
              onClick={() => {
                onClose();
                onOpenCaseLibrary();
              }}
            >
              前往用例库查看
            </Button>
          )}
          <Button
            onClick={() => {
              if (generating) abortRef.current = true;
              onClose();
            }}
          >
            关闭
          </Button>
          {generating ? (
            <Button
              danger
              icon={<StopOutlined />}
              onClick={() => {
                abortRef.current = true;
              }}
            >
              停止生成
            </Button>
          ) : (
            <Button
              type="primary"
              icon={<ExperimentOutlined />}
              loading={importing}
              disabled={selectedIds.length === 0}
              onClick={() => void handleStartGenerate()}
            >
              开始生成 ({selectedIds.length} 个接口)
            </Button>
          )}
        </Space>
      }
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }} data-testid="wb-batch-gen-modal">
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: 8,
          }}
        >
          <Select
            size="small"
            showSearch
            optionFilterProp="label"
            value={groupFilter}
            onChange={setGroupFilter}
            options={groupOptions}
            style={{ width: 200 }}
            aria-label="按分组筛选接口"
          />
          <Input
            size="small"
            allowClear
            prefix={<SearchOutlined style={{ color: '#94a3b8' }} />}
            placeholder="搜索接口名称 / URL"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            style={{ width: 220 }}
          />
          <Button
            size="small"
            onClick={() => setSelectedIds(filteredCases.map((tc) => tc.id))}
          >
            全选当前 ({filteredCases.length})
          </Button>
          <Button
            size="small"
            disabled={selectedIds.length === 0}
            onClick={() => setSelectedIds([])}
          >
            清空
          </Button>
          <span style={{ marginLeft: 'auto', fontSize: 13, color: '#56606b' }}>
            已选 <strong>{selectedIds.length}</strong> 个接口
          </span>
        </div>

        <Table
          size="small"
          rowKey="id"
          pagination={false}
          scroll={{ y: 240 }}
          dataSource={filteredCases}
          rowSelection={{
            selectedRowKeys: selectedIds,
            onChange: (keys) => setSelectedIds(keys.map(String)),
          }}
          columns={[
            {
              title: '方法',
              dataIndex: 'method',
              width: 72,
              render: (m: string) => (
                <span
                  style={{
                    fontWeight: 700,
                    fontSize: 12,
                    color: METHOD_TEXT_COLOR[m?.toUpperCase()] || '#334155',
                  }}
                >
                  {m}
                </span>
              ),
            },
            { title: '接口名称', dataIndex: 'title', ellipsis: true },
            { title: 'URL', dataIndex: 'url', ellipsis: true },
            {
              title: '分组',
              dataIndex: 'group_path',
              width: 160,
              ellipsis: true,
              render: (g: string | null) => g || '未分组',
            },
          ]}
        />

        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: '10px 18px',
            padding: '10px 12px',
            background: '#f2f5f8',
            borderRadius: 8,
            border: '1px solid #dde3e9',
          }}
        >
          <Space size={6} wrap>
            <span style={{ fontSize: 13, color: '#434a52' }}>每接口生成</span>
            <InputNumber
              size="small"
              min={1}
              max={50}
              value={maxCasesPerApi}
              onChange={(val) => setMaxCasesPerApi(typeof val === 'number' ? val : 5)}
              style={{ width: 68 }}
              aria-label="每个接口生成条数"
            />
            <span style={{ fontSize: 13, color: '#434a52' }}>条</span>
            {COUNT_PRESETS.map((n) => (
              <Button
                key={n}
                size="small"
                type={maxCasesPerApi === n ? 'primary' : 'default'}
                onClick={() => setMaxCasesPerApi(n)}
              >
                {n}
              </Button>
            ))}
          </Space>

          <Space size={6} wrap>
            <span style={{ fontSize: 13, color: '#434a52' }}>场景</span>
            <Checkbox.Group
              options={CASE_TYPE_OPTIONS}
              value={caseTypes}
              onChange={(vals) => setCaseTypes(vals.map(String))}
            />
          </Space>

          <Checkbox
            checked={autoImport}
            onChange={(e) => setAutoImport(e.target.checked)}
          >
            生成后自动导入用例库
          </Checkbox>
        </div>

        {(generating || progressTotal > 0) && (
          <div>
            <Progress
              percent={percent}
              status={generating ? 'active' : failedCount > 0 ? 'exception' : 'success'}
            />
            <div style={{ fontSize: 13, color: '#56606b' }}>
              {generating
                ? `正在生成 (${progressDone}/${progressTotal}): ${currentTitle}`
                : `已完成 ${progressDone}/${progressTotal}${failedCount ? `，失败 ${failedCount} 个接口` : ''}`}
            </div>
          </div>
        )}

        {importedCount !== null && (
          <Alert
            type="success"
            showIcon
            message={`已成功导入 ${importedCount} 条用例到用例库`}
            action={
              onOpenCaseLibrary ? (
                <Button
                  size="small"
                  type="primary"
                  onClick={() => {
                    onClose();
                    onOpenCaseLibrary();
                  }}
                >
                  前往用例库查看
                </Button>
              ) : undefined
            }
          />
        )}

        {previewCases.length > 0 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span style={{ fontWeight: 600, fontSize: 13.5 }}>
                生成结果预览 ({previewCases.length} 条)
              </span>
              <Button
                size="small"
                type="primary"
                loading={importing}
                disabled={selectedPreviewKeys.length === 0}
                onClick={() => void handleImportPreview()}
              >
                导入选中用例 ({selectedPreviewKeys.length})
              </Button>
            </div>
            <Table
              size="small"
              rowKey="__previewKey"
              pagination={{ pageSize: 8 }}
              dataSource={previewCases}
              rowSelection={{
                selectedRowKeys: selectedPreviewKeys,
                onChange: setSelectedPreviewKeys,
              }}
              columns={[
                { title: '关联接口', dataIndex: 'interface_name', width: 150, ellipsis: true },
                { title: '用例标题', dataIndex: 'title', ellipsis: true },
                {
                  title: '场景',
                  dataIndex: 'case_type',
                  width: 72,
                  render: (t: string) => <Tag style={{ margin: 0 }}>{t}</Tag>,
                },
                { title: '优先级', dataIndex: 'priority', width: 68 },
              ]}
            />
          </div>
        )}
      </div>
    </Modal>
  );
}
