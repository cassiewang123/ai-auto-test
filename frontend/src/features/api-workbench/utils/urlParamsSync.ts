import {
  extractUrlParamsObject,
  mergeParamsIntoUrl,
  stripUrlQuery,
} from '../../../utils/caseRequestBody';
import type { KeyValueDraftRow } from '../store/types';
import { createKeyValueDraftRow } from './draftMapper';

const PATH_PARAM_RE = /\/(?::([A-Za-z_]\w*)|\{([A-Za-z_]\w*)\})(?=\/|$|\?|#)/g;

/**
 * 从 URL 的路径部分提取 `:param` 或 `{param}` 变量名（忽略 `{{var}}` 与 query/hash）。
 */
export function extractPathParams(url: string): string[] {
  const raw = String(url ?? '');
  const endCandidates = [raw.indexOf('?'), raw.indexOf('#')].filter((i) => i >= 0);
  const pathEnd = endCandidates.length > 0 ? Math.min(...endCandidates) : raw.length;
  // 先剔除 {{...}} 避免被误当成 /{var}/
  const path = raw.slice(0, pathEnd).replace(/\{\{[^}]*\}\}/g, '');

  const seen = new Set<string>();
  let match: RegExpExecArray | null;
  PATH_PARAM_RE.lastIndex = 0;
  while ((match = PATH_PARAM_RE.exec(path)) !== null) {
    const name = match[1] || match[2];
    if (name) seen.add(name);
  }
  return Array.from(seen);
}

/**
 * 根据 URL 的 query 字符串同步生成 Params 行（保留未勾选/禁用行，仅刷新启用的同名行或追加新行）。
 */
export function syncParamsFromUrl(
  url: string,
  existingParams: KeyValueDraftRow[]
): KeyValueDraftRow[] {
  const parsed = extractUrlParamsObject(url);
  const parsedKeys = Object.keys(parsed);
  const next: KeyValueDraftRow[] = [];
  const usedKeys = new Set<string>();

  for (const row of existingParams) {
    if (!row.enabled) {
      next.push(row);
      continue;
    }
    const key = row.key.trim();
    if (!key) continue;
    if (key in parsed) {
      next.push({ ...row, value: parsed[key] });
      usedKeys.add(key);
    }
  }

  for (const key of parsedKeys) {
    if (!usedKeys.has(key)) {
      next.push(createKeyValueDraftRow(key, parsed[key], true));
    }
  }
  return next;
}

/**
 * 根据启用的 Params 行把 query 参数同步回 URL（保留 base URL、路径变量和 #hash）。
 */
export function syncUrlFromParams(
  url: string,
  params: KeyValueDraftRow[]
): string {
  const active: Record<string, string> = {};
  for (const row of params) {
    if (!row.enabled) continue;
    const key = row.key.trim();
    if (!key) continue;
    active[key] = row.value;
  }
  if (Object.keys(active).length === 0) {
    return stripUrlQuery(url);
  }
  return mergeParamsIntoUrl(url, JSON.stringify(active));
}
