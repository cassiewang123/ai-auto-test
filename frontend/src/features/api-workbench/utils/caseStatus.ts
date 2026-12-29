import type { TestCase } from '../../../types';
import type { LatestCaseStatus } from '../hooks/useApiTreeQuery';

export interface ManualColorMeta {
  key: 'green' | 'red' | 'yellow' | 'gray' | 'blue';
  status: 'passed' | 'failed' | 'error' | 'skipped' | 'resolved';
  label: string;
  shortLabel: string;
  color: string;
}

/**
 * 与旧版 ApiListPage 完全一致的手动状态标色口径：
 * color_tag 存颜色键（green/red/yellow/gray/blue），也兼容历史/新版直接存状态名。
 */
export const MANUAL_COLORS: ManualColorMeta[] = [
  { key: 'green', status: 'passed', label: '绿色（通过）', shortLabel: '通过', color: '#52c41a' },
  { key: 'red', status: 'failed', label: '红色（失败）', shortLabel: '失败', color: '#ff4d4f' },
  { key: 'yellow', status: 'error', label: '黄色（错误）', shortLabel: '错误', color: '#faad14' },
  { key: 'gray', status: 'skipped', label: '灰色（跳过）', shortLabel: '跳过', color: '#bfbfbf' },
  { key: 'blue', status: 'resolved', label: '蓝色（已处理）', shortLabel: '已处理', color: '#1677ff' },
];

const COLOR_TO_STATUS: Record<string, string> = {
  green: 'passed',
  red: 'failed',
  yellow: 'error',
  gray: 'skipped',
  blue: 'resolved',
  passed: 'passed',
  failed: 'failed',
  error: 'error',
  skipped: 'skipped',
  resolved: 'resolved',
};

export interface StatusMeta {
  key: string;
  label: string;
  color: string;
  tagColor: string;
}

export const STATUS_META: Record<string, StatusMeta> = {
  passed: { key: 'passed', label: '通过', color: '#52c41a', tagColor: 'green' },
  failed: { key: 'failed', label: '失败', color: '#ff4d4f', tagColor: 'red' },
  error: { key: 'error', label: '错误', color: '#faad14', tagColor: 'orange' },
  skipped: { key: 'skipped', label: '跳过', color: '#bfbfbf', tagColor: 'default' },
  resolved: { key: 'resolved', label: '已处理', color: '#1677ff', tagColor: 'blue' },
  none: { key: 'none', label: '未执行', color: '#d9d9d9', tagColor: 'default' },
};

/** 归一化 color_tag：把历史状态名映射到旧版颜色键，空值返回 '' */
export function normalizeColorTagKey(colorTag?: string | null): string {
  if (!colorTag) return '';
  const lower = colorTag.trim().toLowerCase();
  if (lower in COLOR_TO_STATUS) {
    const matched = MANUAL_COLORS.find((m) => m.key === lower || m.status === lower);
    return matched ? matched.key : lower;
  }
  return '';
}

/** 计算一条接口的最终状态：手动标色优先，其次最近执行结果，无则返回 'none' */
export function resolveCaseStatus(
  colorTag?: string | null,
  autoStatus?: string | null
): string {
  if (colorTag) {
    const mapped = COLOR_TO_STATUS[colorTag.trim().toLowerCase()];
    if (mapped) return mapped;
  }
  if (autoStatus) {
    const lower = autoStatus.trim().toLowerCase();
    if (lower) return lower;
  }
  return 'none';
}

export interface StatusCounts {
  all: number;
  passed: number;
  failed: number;
  error: number;
  skipped: number;
  resolved: number;
  none: number;
}

export function computeStatusCounts(
  cases: readonly TestCase[],
  statuses: Record<string, LatestCaseStatus>
): StatusCounts {
  const counts: StatusCounts = {
    all: cases.length,
    passed: 0,
    failed: 0,
    error: 0,
    skipped: 0,
    resolved: 0,
    none: 0,
  };
  for (const tc of cases) {
    const s = resolveCaseStatus(tc.color_tag, statuses[tc.id]?.status);
    if (s === 'passed') counts.passed += 1;
    else if (s === 'failed') counts.failed += 1;
    else if (s === 'error') counts.error += 1;
    else if (s === 'skipped') counts.skipped += 1;
    else if (s === 'resolved') counts.resolved += 1;
    else counts.none += 1;
  }
  return counts;
}
