import { useCallback, useState } from 'react';
import { message } from 'antd';
import { useQueryClient } from '@tanstack/react-query';
import { testCaseApi } from '../../../services/api';
import { useWorkbenchStore } from '../store/useWorkbenchStore';
import { draftToSavePayload } from '../utils/draftMapper';
import { workbenchQueryKeys } from './useApiTreeQuery';

export function useSaveCase(projectId?: string | null) {
  const queryClient = useQueryClient();
  const [saving, setSaving] = useState(false);

  const saveTab = useCallback(
    async (
      tabId: string,
      overrides?: { title?: string; group_path?: string; forceCreate?: boolean }
    ) => {
      const state = useWorkbenchStore.getState();
      const tab = state.tabs.find((t) => t.id === tabId);
      const draft = state.drafts[tabId];
      if (!tab || !draft) return null;

      const mergedDraft = {
        ...draft,
        ...(overrides?.title !== undefined ? { title: overrides.title } : {}),
        ...(overrides?.group_path !== undefined ? { group_path: overrides.group_path } : {}),
      };

      let payload;
      try {
        payload = await draftToSavePayload(mergedDraft, projectId);
      } catch (err: any) {
        message.error(err?.message || '参数校验失败');
        return null;
      }

      setSaving(true);
      try {
        const shouldCreate = overrides?.forceCreate || tab.kind === 'draft' || !tab.caseId;
        const res = shouldCreate
          ? await testCaseApi.create(payload)
          : await testCaseApi.update(tab.caseId!, payload);
        const saved = res.data;
        if (saved) {
          useWorkbenchStore.getState().markTabSaved(tabId, saved);
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.cases(projectId) }),
            queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.groups(projectId) }),
            queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.caseDetail(saved.id) }),
          ]);
          message.success(shouldCreate ? '已保存到接口目录' : '已保存修改');
          return saved;
        }
        return null;
      } catch (err: any) {
        message.error(err?.message || '保存失败');
        return null;
      } finally {
        setSaving(false);
      }
    },
    [projectId, queryClient]
  );

  return { saveTab, saving };
}
