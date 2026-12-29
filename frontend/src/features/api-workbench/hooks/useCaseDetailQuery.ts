import { useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { testCaseApi } from '../../../services/api';
import { useWorkbenchStore } from '../store/useWorkbenchStore';
import { workbenchQueryKeys } from './useApiTreeQuery';

/**
 * 打开已保存接口 Tab 时按需拉取完整详情（含断言/脚本/文件），
 * 仅在当前 Tab 未被用户修改（!isDirty）时水合到草稿。
 */
export function useCaseDetailQuery(caseId?: string | null) {
  const hydrateCaseDraft = useWorkbenchStore((s) => s.hydrateCaseDraft);
  const query = useQuery({
    queryKey: workbenchQueryKeys.caseDetail(caseId || ''),
    queryFn: async () => {
      const res = await testCaseApi.get(caseId!);
      return res.data;
    },
    enabled: Boolean(caseId),
    staleTime: 15_000,
  });

  useEffect(() => {
    if (caseId && query.data) {
      hydrateCaseDraft(caseId, query.data);
    }
  }, [caseId, hydrateCaseDraft, query.data]);

  return query;
}
