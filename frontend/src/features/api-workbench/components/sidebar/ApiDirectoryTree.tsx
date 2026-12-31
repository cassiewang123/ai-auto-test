import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Dropdown,
  Empty,
  Form,
  Input,
  Modal,
  Select,
  Spin,
  Tree,
  message,
  type MenuProps,
} from 'antd';
import type { DataNode, TreeProps } from 'antd/es/tree';
import {
  BgColorsOutlined,
  CopyOutlined,
  DeleteOutlined,
  DownloadOutlined,
  EditOutlined,
  ExperimentOutlined,
  FolderAddOutlined,
  FolderOpenOutlined,
  FolderOutlined,
  PlayCircleOutlined,
  PlusOutlined,
  SwapOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { apiGroupApi, testCaseApi } from '../../../../services/api';
import {
  buildGroupSelectOptions,
  buildGroupTree,
  normalizeGroupPath,
  type GroupTreeItem,
} from '../../../../utils/apiModules';
import type { TestCase } from '../../../../types';
import {
  workbenchQueryKeys,
  type ApiGroupItem,
  type LatestCaseStatus,
} from '../../hooks/useApiTreeQuery';
import { MANUAL_COLORS, resolveCaseStatus } from '../../utils/caseStatus';
import { useWorkbenchStore } from '../../store/useWorkbenchStore';
import { METHOD_TEXT_COLOR } from '../tabs/RequestTabBar';
import type { TreeFilterValue } from './TreeFilterBar';

const STATUS_DOT_COLOR: Record<string, string> = {
  passed: '#16a34a',
  failed: '#dc2626',
  error: '#d97706',
  skipped: '#94a3b8',
  resolved: '#2563eb',
};

const GROUP_PREFIX = 'group::';
const CASE_PREFIX = 'case::';

export interface ApiDirectoryTreeProps {
  projectId?: string | null;
  cases: TestCase[];
  groups: ApiGroupItem[];
  statuses: Record<string, LatestCaseStatus>;
  loading: boolean;
  searchText: string;
  filter: TreeFilterValue;
  activeCaseId: string | null;
  checkable: boolean;
  checkedCaseIds: string[];
  onCheckedChange: (caseIds: string[]) => void;
  onSelectCase: (tc: TestCase, preview: boolean) => void;
  onNewCaseInGroup: (groupPath: string) => void;
  onBatchRunGroup: (caseIds: string[]) => void;
  onBatchGenerateGroup?: (caseIds: string[]) => void;
  onViewGroupInTable?: (groupPath: string) => void;
  externalNewGroupSignal?: number;
  globalStatusFilter?: string | null;
}

function collectGroupPath(group: ApiGroupItem): string {
  if (group.path) return normalizeGroupPath(group.path);
  return normalizeGroupPath(
    [group.parent_path, group.name].filter(Boolean).join('/')
  );
}

export default function ApiDirectoryTree({
  projectId,
  cases,
  groups,
  statuses,
  loading,
  searchText,
  filter,
  activeCaseId,
  checkable,
  checkedCaseIds,
  onCheckedChange,
  onSelectCase,
  onNewCaseInGroup,
  onBatchRunGroup,
  onBatchGenerateGroup,
  onViewGroupInTable,
  externalNewGroupSignal = 0,
  globalStatusFilter = null,
}: ApiDirectoryTreeProps) {
  const queryClient = useQueryClient();
  const containerRef = useRef<HTMLDivElement>(null);
  const [treeHeight, setTreeHeight] = useState(420);
  const [expandedKeys, setExpandedKeys] = useState<React.Key[]>([]);
  const [hasInitExpanded, setHasInitExpanded] = useState(false);

  // 分组创建/重命名弹窗
  const [groupModal, setGroupModal] = useState<{
    mode: 'create' | 'rename';
    parentPath: string;
    group?: ApiGroupItem;
  } | null>(null);
  const [groupForm] = Form.useForm();
  const [submittingGroup, setSubmittingGroup] = useState(false);
  const [renameCase, setRenameCase] = useState<TestCase | null>(null);
  const [renameCaseForm] = Form.useForm();
  const [submittingCaseRename, setSubmittingCaseRename] = useState(false);
  const [moveGroupSource, setMoveGroupSource] = useState<string | null>(null);
  const [moveGroupTarget, setMoveGroupTarget] = useState<string>('');

  useEffect(() => {
    if (externalNewGroupSignal > 0) {
      groupForm.resetFields();
      groupForm.setFieldsValue({ name: '' });
      setGroupModal({ mode: 'create', parentPath: '' });
    }
  }, [externalNewGroupSignal, groupForm]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const measure = () => {
      const h = el.clientHeight;
      if (h > 80) setTreeHeight(Math.max(180, h - 8));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const groupMetaByPath = useMemo(() => {
    const map = new Map<string, ApiGroupItem>();
    for (const g of groups) {
      const p = collectGroupPath(g);
      if (p) map.set(p, g);
    }
    return map;
  }, [groups]);

  const caseMap = useMemo(() => {
    const map = new Map<string, TestCase>();
    for (const c of cases) map.set(c.id, c);
    return map;
  }, [cases]);

  const filteredCases = useMemo(() => {
    const kw = searchText.trim().toLowerCase();
    return cases.filter((tc) => {
      if (filter.ungroupedOnly && normalizeGroupPath(tc.group_path)) return false;
      if (
        filter.methods.length > 0 &&
        !filter.methods.includes((tc.method || 'GET').toUpperCase())
      ) {
        return false;
      }
      if (globalStatusFilter) {
        const effective = resolveCaseStatus(tc.color_tag, statuses[tc.id]?.status);
        if (effective !== globalStatusFilter) return false;
      }
      if (filter.statuses.length > 0) {
        const effective = resolveCaseStatus(tc.color_tag, statuses[tc.id]?.status);
        const normalized = effective === 'none' ? 'unexecuted' : effective;
        if (!filter.statuses.includes(normalized) && !filter.statuses.includes(effective)) {
          return false;
        }
      }
      if (kw) {
        const hay = `${tc.title} ${tc.url} ${tc.group_path || ''}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [cases, filter, globalStatusFilter, searchText, statuses]);

  const groupBuckets = useMemo(() => {
    const map = new Map<string, TestCase[]>();
    for (const tc of filteredCases) {
      const p = normalizeGroupPath(tc.group_path);
      const bucket = map.get(p);
      if (bucket) bucket.push(tc);
      else map.set(p, [tc]);
    }
    for (const list of map.values()) {
      list.sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0));
    }
    return map;
  }, [filteredCases]);

  const invalidateTree = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.cases(projectId) }),
      queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.groups(projectId) }),
      queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.statuses(projectId) }),
    ]);
  };

  function collectDescendantCaseIds(path: string): string[] {
    const normalized = normalizeGroupPath(path);
    return filteredCases
      .filter((tc) => {
        const p = normalizeGroupPath(tc.group_path);
        return normalized ? p === normalized || p.startsWith(`${normalized}/`) : !p;
      })
      .map((tc) => tc.id);
  }

  function renderCaseNode(tc: TestCase): DataNode {
    const method = (tc.method || 'GET').toUpperCase();
    const status = resolveCaseStatus(tc.color_tag, statuses[tc.id]?.status);
    const dotColor = status === 'none' ? undefined : STATUS_DOT_COLOR[status];
    const statusClass = status !== 'none' ? ` is-${status}` : '';

    const setManualColor = async (colorKey: string | null) => {
      try {
        await testCaseApi.update(tc.id, { color_tag: colorKey });
        message.success(colorKey ? '已更新状态标记颜色' : '已清除手动颜色，恢复自动着色');
        await invalidateTree();
      } catch (err: any) {
        message.error(err?.message || '设置颜色失败');
      }
    };

    const menuItems: MenuProps['items'] = [
      {
        key: 'open-pinned',
        icon: <PlusOutlined />,
        label: '在固定标签中打开',
        onClick: () => onSelectCase(tc, false),
      },
      {
        key: 'rename-case',
        icon: <EditOutlined />,
        label: '重命名接口',
        onClick: () => {
          // 接管重命名态：若该接口标签页正在内联编辑标题，由 store 通知其让位
          useWorkbenchStore.getState().setTitleEditOwner({ caseId: tc.id, source: 'tree' });
          const tabDraft = useWorkbenchStore.getState().drafts[tc.id];
          const openTab = useWorkbenchStore.getState().tabs.find((t) => t.id === tc.id);
          // 若标签页有未保存的内联标题修改，用当前草稿标题预填重命名弹窗，避免静默丢弃
          const prefillTitle = openTab?.isDirty && tabDraft?.title ? tabDraft.title : tc.title;
          renameCaseForm.resetFields();
          renameCaseForm.setFieldsValue({ title: prefillTitle });
          setRenameCase(tc);
        },
      },
      {
        key: 'copy',
        icon: <CopyOutlined />,
        label: '复制接口',
        onClick: async () => {
          try {
            const res = await testCaseApi.copy(tc.id);
            message.success('已复制接口');
            await invalidateTree();
            if (res.data) onSelectCase(res.data, false);
          } catch (err: any) {
            message.error(err?.message || '复制失败');
          }
        },
      },
      {
        key: 'color',
        icon: <BgColorsOutlined />,
        label: '设置状态颜色',
        children: [
          ...MANUAL_COLORS.map((item) => ({
            key: `color-${item.key}`,
            label: (
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <Badge color={item.color} />
                {item.label}
              </span>
            ),
            onClick: () => void setManualColor(item.key),
          })),
          { type: 'divider' as const },
          {
            key: 'color-clear',
            label: '清除颜色（恢复按执行结果）',
            onClick: () => void setManualColor(null),
          },
        ],
      },
      {
        key: 'download-doc',
        icon: <DownloadOutlined />,
        label: '下载接口文档',
        onClick: async () => {
          try {
            await testCaseApi.downloadDoc(tc.id);
          } catch (err: any) {
            message.error(err?.message || '下载文档失败');
          }
        },
      },
      { type: 'divider' },
      {
        key: 'delete',
        icon: <DeleteOutlined />,
        danger: true,
        label: '删除接口',
        onClick: () => {
          Modal.confirm({
            title: `删除接口「${tc.title}」？`,
            okText: '删除',
            okType: 'danger',
            cancelText: '取消',
            onOk: async () => {
              try {
                await testCaseApi.delete(tc.id);
                message.success('已删除');
                await invalidateTree();
              } catch (err: any) {
                message.error(err?.message || '删除失败');
              }
            },
          });
        },
      },
    ];

    return {
      key: `${CASE_PREFIX}${tc.id}`,
      isLeaf: true,
      title: (
        <Dropdown trigger={['contextMenu']} menu={{ items: menuItems }}>
          <div
            className={`wb-tree-node-case${statusClass}`}
            data-testid={`wb-tree-case-${tc.id}`}
            onDoubleClick={(e) => {
              e.stopPropagation();
              onSelectCase(tc, false);
            }}
            title={`${method} ${tc.url}`}
          >
            <span
              className="wb-tree-status-bar"
              style={{ background: dotColor || 'transparent' }}
              title={dotColor ? `状态: ${status}` : undefined}
            />
            <span
              className="wb-tree-method"
              style={{ color: METHOD_TEXT_COLOR[method] || '#434a52' }}
            >
              {method === 'DELETE' ? 'DEL' : method.slice(0, 4)}
            </span>
            <span className="wb-tree-case-title">{tc.title}</span>
          </div>
        </Dropdown>
      ),
    };
  }

  function buildFolderNode(item: GroupTreeItem): DataNode {
    const isUngrouped = item.path === '';
    const groupMeta = groupMetaByPath.get(item.path);
    const childFolderNodes = item.children.map(buildFolderNode);
    const directCaseNodes = (groupBuckets.get(item.path) ?? []).map(renderCaseNode);
    const menuItems: MenuProps['items'] = [
      {
        key: 'new-case',
        icon: <PlusOutlined />,
        label: '在此分组新建接口',
        onClick: () => onNewCaseInGroup(item.path),
      },
      ...(!isUngrouped
        ? [
            {
              key: 'new-sub',
              icon: <FolderAddOutlined />,
              label: '新建子分组',
              onClick: () => {
                groupForm.resetFields();
                groupForm.setFieldsValue({ name: '' });
                setGroupModal({ mode: 'create', parentPath: item.path });
              },
            },
            ...(groupMeta
              ? [
                  {
                    key: 'rename',
                    icon: <EditOutlined />,
                    label: '重命名分组',
                    onClick: () => {
                      groupForm.resetFields();
                      groupForm.setFieldsValue({ name: groupMeta.name });
                      setGroupModal({
                        mode: 'rename',
                        parentPath: groupMeta.parent_path || '',
                        group: groupMeta,
                      });
                    },
                  },
                ]
              : []),
          ]
        : []),
      {
        key: 'run-group',
        icon: <PlayCircleOutlined />,
        label: '批量执行本分组',
        onClick: () => {
          const ids = collectDescendantCaseIds(item.path);
          if (ids.length === 0) {
            message.info('当前分组暂无可执行接口');
            return;
          }
          onBatchRunGroup(ids);
        },
      },
      ...(onBatchGenerateGroup
        ? [
            {
              key: 'batch-gen-cases',
              icon: <ExperimentOutlined />,
              label: '批量生成本分组用例',
              onClick: () => {
                const ids = collectDescendantCaseIds(item.path);
                if (ids.length === 0) {
                  message.info('当前分组暂无可生成用例的接口');
                  return;
                }
                onBatchGenerateGroup(ids);
              },
            },
          ]
        : []),
      ...(onViewGroupInTable
        ? [
            {
              key: 'view-table',
              icon: <UnorderedListOutlined />,
              label: '在列表视图查看此分组',
              onClick: () => onViewGroupInTable(item.path),
            },
          ]
        : []),
      {
        key: 'move-group',
        icon: <SwapOutlined />,
        label: '整组迁移到其他分组...',
        onClick: () => {
          setMoveGroupTarget('');
          setMoveGroupSource(item.path);
        },
      },
      ...(!isUngrouped && groupMeta
        ? [
            { type: 'divider' as const },
            {
              key: 'delete-group',
              icon: <DeleteOutlined />,
              danger: true,
              label: '删除分组',
              onClick: () => {
                if (String(groupMeta.id).startsWith('derived::')) {
                  message.info('该分组由接口分组路径决定，请先删除或移动其中接口');
                  return;
                }
                Modal.confirm({
                  title: `删除分组「${item.name}」？`,
                  content: '其下接口会移动到上级分组，不会被删除。',
                  okText: '删除',
                  okType: 'danger',
                  cancelText: '取消',
                  onOk: async () => {
                    try {
                      const res = await apiGroupApi.remove(groupMeta.id);
                      const moved = (res as any)?.data?.moved_cases;
                      message.success(
                        `分组已删除${moved ? `，${moved} 个接口已移至上级分组` : ''}`
                      );
                      await invalidateTree();
                    } catch (err: any) {
                      message.error(err?.message || '删除分组失败');
                    }
                  },
                });
              },
            },
          ]
        : []),
    ];

    const key = `${GROUP_PREFIX}${item.path || '__ungrouped__'}`;
    return {
      key,
      isLeaf: false,
      children: [...childFolderNodes, ...directCaseNodes],
      title: (
        <Dropdown trigger={['contextMenu']} menu={{ items: menuItems }}>
          <div className="wb-tree-node-folder">
            {expandedKeys.includes(key) ? (
              <FolderOpenOutlined style={{ color: '#0f766e', fontSize: 14 }} />
            ) : (
              <FolderOutlined style={{ color: '#64748b', fontSize: 14 }} />
            )}
            <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {item.name}
            </span>
            <span className="wb-tree-node-count">{item.totalCount}</span>
          </div>
        </Dropdown>
      ),
    };
  }

  const hasActiveFilter = useMemo(
    () =>
      Boolean(searchText.trim()) ||
      Boolean(globalStatusFilter) ||
      filter.methods.length > 0 ||
      filter.statuses.length > 0 ||
      filter.ungroupedOnly,
    [filter, globalStatusFilter, searchText]
  );

  const extraPaths = useMemo(() => {
    if (hasActiveFilter) return [];
    return Array.from(groupMetaByPath.keys());
  }, [groupMetaByPath, hasActiveFilter]);

  const groupTreeItems = useMemo(
    () => buildGroupTree(filteredCases, extraPaths, { includeUngrouped: true }),
    [extraPaths, filteredCases]
  );

  const treeData = useMemo(
    () => groupTreeItems.map(buildFolderNode),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [groupTreeItems, expandedKeys, statuses, groupBuckets]
  );

  // 初始化默认展开一级分组
  useEffect(() => {
    if (hasInitExpanded || groupTreeItems.length === 0) return;
    setExpandedKeys(
      groupTreeItems.map((item) => `${GROUP_PREFIX}${item.path || '__ungrouped__'}`)
    );
    setHasInitExpanded(true);
  }, [groupTreeItems, hasInitExpanded]);

  // 搜索或任一筛选条件生效时自动展开全部命中分组（依赖 groupTreeItems 避免渲染死循环）
  useEffect(() => {
    if (!hasActiveFilter) return;
    const keys: React.Key[] = [];
    const walk = (items: GroupTreeItem[]) => {
      for (const item of items) {
        keys.push(`${GROUP_PREFIX}${item.path || '__ungrouped__'}`);
        if (item.children.length > 0) walk(item.children);
      }
    };
    walk(groupTreeItems);
    setExpandedKeys((prev) => {
      if (prev.length === keys.length && prev.every((k, i) => k === keys[i])) {
        return prev;
      }
      return keys;
    });
  }, [hasActiveFilter, groupTreeItems]);

  const handleSelect: TreeProps['onSelect'] = (keys, info) => {
    const first = String(keys[0] ?? info?.node?.key ?? '');
    if (first.startsWith(CASE_PREFIX)) {
      const id = first.slice(CASE_PREFIX.length);
      const tc = caseMap.get(id);
      if (tc) onSelectCase(tc, true);
    }
  };

  const handleCheck: TreeProps['onCheck'] = (checked) => {
    const list = Array.isArray(checked) ? checked : checked.checked;
    const caseIds = list
      .map((k) => String(k))
      .filter((k) => k.startsWith(CASE_PREFIX))
      .map((k) => k.slice(CASE_PREFIX.length));
    onCheckedChange(caseIds);
  };

  const handleDrop: TreeProps['onDrop'] = async (info) => {
    const dragKey = String(info.dragNode.key);
    const dropKey = String(info.node.key);
    if (!dragKey.startsWith(CASE_PREFIX)) return;
    const dragCaseId = dragKey.slice(CASE_PREFIX.length);
    const dragCase = caseMap.get(dragCaseId);
    if (!dragCase) return;

    try {
      if (dropKey.startsWith(GROUP_PREFIX)) {
        const targetRaw = dropKey.slice(GROUP_PREFIX.length);
        const targetGroup = targetRaw === '__ungrouped__' ? null : targetRaw;
        await testCaseApi.batchMove([dragCaseId], projectId ?? null, targetGroup);
        message.success('已移动到目标分组');
        await invalidateTree();
        return;
      }

      if (dropKey.startsWith(CASE_PREFIX)) {
        const targetCaseId = dropKey.slice(CASE_PREFIX.length);
        const targetCase = caseMap.get(targetCaseId);
        if (!targetCase) return;

        const targetGroup = normalizeGroupPath(targetCase.group_path) || null;
        const sourceGroup = normalizeGroupPath(dragCase.group_path) || null;
        if (targetGroup !== sourceGroup) {
          await testCaseApi.batchMove([dragCaseId], projectId ?? null, targetGroup);
          message.success('已移动到目标分组');
          await invalidateTree();
          return;
        }

        // 同分组排序
        const siblings = [...(groupBuckets.get(sourceGroup || '') ?? [])];
        const fromIdx = siblings.findIndex((c) => c.id === dragCaseId);
        const toIdx = siblings.findIndex((c) => c.id === targetCaseId);
        if (fromIdx < 0 || toIdx < 0 || fromIdx === toIdx) return;
        const [moved] = siblings.splice(fromIdx, 1);
        siblings.splice(toIdx, 0, moved);
        await testCaseApi.reorder(siblings.map((c) => c.id));
        message.success('已更新接口排序');
        await invalidateTree();
      }
    } catch (err: any) {
      message.error(err?.message || '拖拽操作失败');
    }
  };

  const handleGroupSubmit = async () => {
    try {
      const values = await groupForm.validateFields();
      const name = String(values.name || '').trim();
      if (!name) return;
      setSubmittingGroup(true);
      if (groupModal?.mode === 'rename' && groupModal.group) {
        await apiGroupApi.update(groupModal.group.id, { name });
        message.success('分组已重命名');
      } else {
        await apiGroupApi.create({
          name,
          parent_path: groupModal?.parentPath || null,
          project_id: projectId || null,
        });
        message.success('分组已创建');
      }
      setGroupModal(null);
      await invalidateTree();
    } catch (err: any) {
      if (err?.errorFields) return;
      message.error(err?.message || '分组操作失败');
    } finally {
      setSubmittingGroup(false);
    }
  };

  const releaseTreeRenameOwner = (caseId: string) => {
    const owner = useWorkbenchStore.getState().titleEditOwner;
    if (owner?.caseId === caseId && owner.source === 'tree') {
      useWorkbenchStore.getState().setTitleEditOwner(null);
    }
  };

  const handleRenameCaseSubmit = async () => {
    if (!renameCase) return;
    const targetCaseId = renameCase.id;
    try {
      const values = await renameCaseForm.validateFields();
      const title = String(values.title || '').trim();
      if (!title) return;
      setSubmittingCaseRename(true);
      const res = await testCaseApi.update(renameCase.id, { title });
      const store = useWorkbenchStore.getState();
      const openTab = store.tabs.find((t) => t.id === renameCase.id);
      let overwroteInlineTitle = false;
      if (openTab) {
        if (openTab.isDirty) {
          // 有未保存修改：标题以本次已落库的重命名为准，其余未保存字段保留；
          // 同步快照并重算 isDirty，避免残留「未保存修改」假脏标记
          overwroteInlineTitle = store.applySavedCaseTitle(renameCase.id, title);
        } else {
          store.hydrateCaseDraft(renameCase.id, res?.data ?? { ...renameCase, title });
        }
      }
      if (overwroteInlineTitle) {
        message.warning('接口已重命名；该接口标签页中尚未保存的标题修改已被本次重命名覆盖');
      } else {
        message.success('接口已重命名');
      }
      setRenameCase(null);
      releaseTreeRenameOwner(targetCaseId);
      await invalidateTree();
    } catch (err: any) {
      if (err?.errorFields) return;
      message.error(err?.message || '重命名接口失败');
    } finally {
      setSubmittingCaseRename(false);
    }
  };

  return (
    <div ref={containerRef} className="wb-sidebar-tree-wrap" data-testid="wb-directory-tree">
      {loading && cases.length === 0 ? (
        <div style={{ padding: 24, textAlign: 'center' }}>
          <Spin size="small" />
        </div>
      ) : treeData.length === 0 ? (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={searchText ? '未匹配到接口' : '暂无接口'}
          style={{ marginTop: 40 }}
        />
      ) : (
        <Tree
          virtual
          blockNode
          motion={false}
          draggable={!checkable}
          checkable={checkable}
          height={treeHeight}
          itemHeight={34}
          treeData={treeData}
          expandedKeys={expandedKeys}
          onExpand={(keys) => setExpandedKeys(keys)}
          selectedKeys={activeCaseId ? [`${CASE_PREFIX}${activeCaseId}`] : []}
          checkedKeys={checkedCaseIds.map((id) => `${CASE_PREFIX}${id}`)}
          onSelect={handleSelect}
          onCheck={handleCheck}
          onDrop={handleDrop}
        />
      )}

      <Modal
        title={groupModal?.mode === 'rename' ? '重命名分组' : '新建分组'}
        open={Boolean(groupModal)}
        onCancel={() => setGroupModal(null)}
        onOk={handleGroupSubmit}
        confirmLoading={submittingGroup}
        okText="确定"
        cancelText="取消"
        destroyOnHidden
      >
        <Form form={groupForm} layout="vertical">
          {groupModal?.mode === 'create' && groupModal.parentPath && (
            <div style={{ fontSize: 12, color: '#64748b', marginBottom: 8 }}>
              父分组：{groupModal.parentPath}
            </div>
          )}
          <Form.Item
            name="name"
            label="分组名称"
            rules={[{ required: true, message: '请输入分组名称' }]}
          >
            <Input placeholder="例如：订单模块" autoFocus maxLength={64} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="重命名接口"
        open={Boolean(renameCase)}
        onCancel={() => {
          if (renameCase) releaseTreeRenameOwner(renameCase.id);
          setRenameCase(null);
        }}
        onOk={() => void handleRenameCaseSubmit()}
        confirmLoading={submittingCaseRename}
        okText="确定"
        cancelText="取消"
        destroyOnHidden
      >
        <Form form={renameCaseForm} layout="vertical">
          <Form.Item
            name="title"
            label="接口名称"
            rules={[
              { required: true, whitespace: true, message: '请输入接口名称' },
            ]}
          >
            <Input placeholder="输入接口名称" autoFocus maxLength={256} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={`迁移分组「${moveGroupSource || '未分组'}」的接口`}
        open={moveGroupSource !== null}
        onCancel={() => setMoveGroupSource(null)}
        onOk={async () => {
          if (moveGroupSource === null) return;
          const ids = collectDescendantCaseIds(moveGroupSource);
          if (ids.length === 0) {
            message.warning('该分组下没有可迁移的接口');
            setMoveGroupSource(null);
            return;
          }
          try {
            await testCaseApi.batchMove(ids, projectId ?? null, moveGroupTarget || null);
            message.success(`已迁移 ${ids.length} 条接口`);
            setMoveGroupSource(null);
            await invalidateTree();
          } catch (err: any) {
            message.error(err?.message || '迁移分组失败');
          }
        }}
        okText="确定迁移"
        cancelText="取消"
        destroyOnHidden
      >
        <Select
          style={{ width: '100%' }}
          showSearch
          optionFilterProp="label"
          value={moveGroupTarget}
          onChange={setMoveGroupTarget}
          options={buildGroupSelectOptions(
            Array.from(
              new Set([
                ...Array.from(groupMetaByPath.keys()),
                ...cases.map((c) => normalizeGroupPath(c.group_path)).filter(Boolean),
              ])
            ),
            { includeEmpty: true, emptyLabel: '未分组（移出分组）' }
          ).map((o) => ({ value: o.value, label: o.display }))}
          placeholder="选择目标分组"
        />
      </Modal>
    </div>
  );
}
