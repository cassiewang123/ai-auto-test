import { useQuery } from '@tanstack/react-query';
import {
  apiGroupApi,
  historyApi,
  testCaseApi,
  type CallHistoryRecord,
} from '../../../services/api';
import type { TestCase } from '../../../types';

export interface LatestCaseStatus {
  status: string;
  statusCode: number | null;
  duration: number;
  executedAt: string;
}

export interface ApiGroupItem {
  id: string;
  name: string;
  path?: string;
  parent_path?: string | null;
  description?: string | null;
  sort_order?: number;
  project_id?: string | null;
}

export const workbenchQueryKeys = {
  all: ['api-workbench'] as const,
  cases: (projectId?: string | null) =>
    ['api-workbench', 'cases', projectId ?? '__all__'] as const,
  groups: (projectId?: string | null) =>
    ['api-workbench', 'groups', projectId ?? '__all__'] as const,
  statuses: (projectId?: string | null) =>
    ['api-workbench', 'statuses', projectId ?? '__all__'] as const,
  history: (projectId?: string | null) =>
    ['api-workbench', 'history', projectId ?? '__all__'] as const,
  caseDetail: (caseId: string) =>
    ['api-workbench', 'case-detail', caseId] as const,
  dbAssertions: (caseId: string) =>
    ['api-workbench', 'db-assertions', caseId] as const,
};

const CASE_PAGE_SIZE = 200;
const STATUS_PAGE_SIZE = 200;
const MAX_PAGES = 20;

async function fetchAllProjectCases(projectId?: string | null): Promise<TestCase[]> {
  const all: TestCase[] = [];
  for (let page = 1; page <= MAX_PAGES; page += 1) {
    const res = await testCaseApi.list({
      page,
      page_size: CASE_PAGE_SIZE,
      project_id: projectId || undefined,
    });
    const batch = res?.data ?? [];
    all.push(...batch);
    const total = res?.total ?? batch.length;
    if (batch.length === 0 || all.length >= total || batch.length < CASE_PAGE_SIZE) {
      break;
    }
  }
  return all;
}

async function fetchAllLatestStatuses(
  projectId?: string | null
): Promise<Record<string, LatestCaseStatus>> {
  const map: Record<string, LatestCaseStatus> = {};
  for (let page = 0; page < MAX_PAGES; page += 1) {
    const offset = page * STATUS_PAGE_SIZE;
    let rows: CallHistoryRecord[] = [];
    try {
      const res = await historyApi.recentSummary({
        limit: STATUS_PAGE_SIZE,
        offset,
        project_id: projectId || undefined,
      });
      rows = Array.isArray(res?.data) ? res.data : [];
    } catch {
      // 兼容旧接口或 mock 环境无 recentSummary
      if (page > 0) break;
      const fallback = await historyApi.list({
        page: 1,
        page_size: STATUS_PAGE_SIZE,
        project_id: projectId || undefined,
      });
      rows = Array.isArray(fallback?.data) ? fallback.data : [];
      for (const row of rows) {
        if (row.test_case_id && !map[row.test_case_id]) {
          map[row.test_case_id] = {
            status: row.status,
            statusCode: row.status_code,
            duration: row.duration,
            executedAt: row.executed_at,
          };
        }
      }
      break;
    }
    for (const row of rows) {
      if (row.test_case_id && !map[row.test_case_id]) {
        map[row.test_case_id] = {
          status: row.status,
          statusCode: row.status_code,
          duration: row.duration,
          executedAt: row.executed_at,
        };
      }
    }
    if (rows.length < STATUS_PAGE_SIZE) break;
  }
  return map;
}

export function useProjectCasesQuery(projectId?: string | null) {
  return useQuery({
    queryKey: workbenchQueryKeys.cases(projectId),
    queryFn: () => fetchAllProjectCases(projectId),
  });
}

export function useApiGroupsQuery(projectId?: string | null) {
  return useQuery({
    queryKey: workbenchQueryKeys.groups(projectId),
    queryFn: async () => {
      const res = await apiGroupApi.list({ project_id: projectId || undefined });
      return (res?.groups ?? []) as ApiGroupItem[];
    },
  });
}

export function useLatestStatusesQuery(projectId?: string | null) {
  return useQuery({
    queryKey: workbenchQueryKeys.statuses(projectId),
    queryFn: () => fetchAllLatestStatuses(projectId),
  });
}
