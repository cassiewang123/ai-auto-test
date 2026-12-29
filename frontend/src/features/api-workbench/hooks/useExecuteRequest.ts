import { useCallback } from 'react';
import { message } from 'antd';
import { useQueryClient } from '@tanstack/react-query';
import { executionApi } from '../../../services/api';
import { useWorkbenchStore } from '../store/useWorkbenchStore';
import { draftToExecuteRequest } from '../utils/draftMapper';
import { workbenchQueryKeys } from './useApiTreeQuery';

export function useExecuteRequest(options: {
  projectId?: string | null;
  environmentId?: string | null;
}) {
  const queryClient = useQueryClient();
  const { projectId, environmentId } = options;

  const executeTab = useCallback(
    async (tabId: string) => {
      const state = useWorkbenchStore.getState();
      const draft = state.drafts[tabId];
      if (!draft) return;

      let built;
      try {
        built = draftToExecuteRequest(
          draft,
          {},
          environmentId,
          projectId,
          state.sessionCookies
        );
      } catch (err: any) {
        message.error(err?.message || '请求参数校验失败');
        return;
      }

      const prevRuntime = state.runtime[tabId];
      prevRuntime?.abortController?.abort();
      const controller = new AbortController();

      state.setRuntime(tabId, (prev) => ({
        ...prev,
        loading: true,
        abortController: controller,
      }));

      try {
        const res = built.hasMultipartFiles
          ? await executionApi.runMultipart(
              {
                ...built.request,
                fileList: built.fileList,
                fileFields: built.fileFields,
              },
              { signal: controller.signal }
            )
          : await executionApi.run(built.request, { signal: controller.signal });

        const result = res.data;
        const latestStore = useWorkbenchStore.getState();
        // 已被更新的请求取代时静默丢弃过期结果，避免覆盖新请求状态
        if (latestStore.runtime[tabId]?.abortController !== controller) {
          return;
        }
        latestStore.setRuntime(tabId, (prev) => ({
          ...prev,
          loading: false,
          abortController: undefined,
          previousResult: prev.lastResult ?? prev.previousResult,
          lastResult: result,
        }));
        if (Array.isArray(result.session_cookies) && result.session_cookies.length > 0) {
          latestStore.mergeSessionCookies(result.session_cookies);
        }

        await Promise.all([
          queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.statuses(projectId) }),
          queryClient.invalidateQueries({ queryKey: workbenchQueryKeys.history(projectId) }),
        ]);
      } catch (err: any) {
        const latestStore = useWorkbenchStore.getState();
        if (latestStore.runtime[tabId]?.abortController !== controller) {
          return;
        }
        const canceled =
          err?.code === 'ERR_CANCELED' ||
          err?.name === 'CanceledError' ||
          err?.name === 'AbortError';
        latestStore.setRuntime(tabId, (prev) => ({
          ...prev,
          loading: false,
          abortController: undefined,
        }));
        if (canceled) {
          message.info('已取消请求');
        } else {
          message.error(err?.message || '请求执行失败');
        }
      }
    },
    [environmentId, projectId, queryClient]
  );

  const cancelTab = useCallback((tabId: string) => {
    const runtime = useWorkbenchStore.getState().runtime[tabId];
    runtime?.abortController?.abort();
  }, []);

  return { executeTab, cancelTab };
}
