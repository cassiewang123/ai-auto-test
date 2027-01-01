import {
  createContext,
  useContext,
  useState,
  useEffect,
  useCallback,
  useRef,
  type ReactNode,
} from 'react';
import { apiClient, authClient } from '../services/http';

// ---------------------------------------------------------------------------
// 类型定义（与后端 schemas/auth.py 对齐）
// ---------------------------------------------------------------------------
export interface RoleInfo {
  id: string;
  name: string;
  description?: string;
  permissions: string[];
  is_active: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface UserInfo {
  id: string;
  username: string;
  email: string;
  is_active: boolean;
  is_superuser: boolean;
  roles: RoleInfo[];
  created_at?: string;
  updated_at?: string;
}

export interface TokenData {
  access_token: string;
  token_type: string;
  user: UserInfo;
}

interface ApiResponse<T = any> {
  code: number;
  message: string;
  data: T;
  detail?: string;
}

interface PageData<T = any> extends ApiResponse<T[]> {
  total: number;
  page: number;
  page_size: number;
}

function unwrapApiData<T>(response: ApiResponse<T> | T): T {
  if (
    response &&
    typeof response === 'object' &&
    'data' in response
  ) {
    return (response as ApiResponse<T>).data;
  }
  return response as T;
}

export interface UserCreatePayload {
  username: string;
  email: string;
  password: string;
  is_active?: boolean;
  is_superuser?: boolean;
}

export interface UserUpdatePayload {
  username?: string;
  email?: string;
  password?: string;
  is_active?: boolean;
  is_superuser?: boolean;
}

export interface RoleCreatePayload {
  name: string;
  description?: string;
  permissions?: string[];
  is_active?: boolean;
}

export interface RoleUpdatePayload {
  name?: string;
  description?: string;
  permissions?: string[];
  is_active?: boolean;
}

const TOKEN_KEY = 'access_token';

// ---------------------------------------------------------------------------
// 认证 / 用户 / 角色 API
// ---------------------------------------------------------------------------
export const authApi = {
  // 认证
  login: (username: string, password: string) =>
    authClient.post<unknown, ApiResponse<TokenData>>('/auth/login', {
      username,
      password,
    }),
  getMe: () => authClient.get<unknown, ApiResponse<UserInfo>>('/auth/me'),
  register: (data: UserCreatePayload) =>
    authClient.post<unknown, ApiResponse<UserInfo>>('/auth/register', data),
  registrationConfig: () =>
    authClient.get<unknown, ApiResponse<{ public_registration_enabled: boolean }>>(
      '/auth/registration-config'
    ),
  changePassword: (data: { old_password: string; new_password: string }) =>
    authClient.post<unknown, ApiResponse<{ message: string; access_token: string; token_type: string; user: UserInfo }>>(
      '/auth/change-password',
      data
    ),
  // 用户管理（走 apiClient，确保 401 过期自动跳转登录）
  listUsers: (params?: { page?: number; page_size?: number; keyword?: string }) =>
    apiClient.get<unknown, PageData<UserInfo>>('/users', { params }),
  createUser: (data: UserCreatePayload) =>
    apiClient.post<unknown, ApiResponse<UserInfo>>('/users', data),
  updateUser: (id: string, data: UserUpdatePayload) =>
    apiClient.put<unknown, ApiResponse<UserInfo>>(`/users/${id}`, data),
  deleteUser: (id: string) =>
    apiClient.delete<unknown, ApiResponse<UserInfo>>(`/users/${id}`),
  assignRoles: (userId: string, roleIds: string[]) =>
    apiClient.post<unknown, ApiResponse<UserInfo>>(`/users/${userId}/roles`, {
      role_ids: roleIds,
    }),
  // 角色管理（走 apiClient，确保 401 过期自动跳转登录）
  listRoles: (params?: { page?: number; page_size?: number; keyword?: string }) =>
    apiClient.get<unknown, PageData<RoleInfo>>('/roles', { params }),
  listAllRoles: () =>
    apiClient.get<unknown, ApiResponse<RoleInfo[]>>('/roles/all'),
  createRole: (data: RoleCreatePayload) =>
    apiClient.post<unknown, ApiResponse<RoleInfo>>('/roles', data),
  updateRole: (id: string, data: RoleUpdatePayload) =>
    apiClient.put<unknown, ApiResponse<RoleInfo>>(`/roles/${id}`, data),
  deleteRole: (id: string) =>
    apiClient.delete<unknown, ApiResponse<RoleInfo>>(`/roles/${id}`),
};

// ---------------------------------------------------------------------------
// 认证上下文
// ---------------------------------------------------------------------------
interface AuthContextValue {
  user: UserInfo | null;
  token: string | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
  refreshUser: () => Promise<void>;
  changePassword: (oldPassword: string, newPassword: string) => Promise<string>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserInfo | null>(null);
  const [token, setToken] = useState<string | null>(
    () => localStorage.getItem(TOKEN_KEY)
  );
  const [loading, setLoading] = useState(true);
  const skipNextMeRef = useRef(false);

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
    localStorage.removeItem(TOKEN_KEY);
  }, []);

  const refreshUser = useCallback(async () => {
    try {
      const res = await authApi.getMe();
      const currentUser = unwrapApiData<UserInfo>(res);
      if (!currentUser?.id || !currentUser.username) {
        throw new Error('认证服务返回了无效的用户信息');
      }
      setUser(currentUser);
    } catch {
      logout();
    }
  }, [logout]);

  // 启动时若有令牌则拉取用户信息（刚由 login 设置完 user 时跳过重复请求）
  useEffect(() => {
    if (token) {
      if (skipNextMeRef.current) {
        skipNextMeRef.current = false;
        setLoading(false);
        return;
      }
      refreshUser().finally(() => setLoading(false));
    } else {
      setLoading(false);
    }
  }, [token, refreshUser]);

  const login = useCallback(
    async (username: string, password: string) => {
      const res = await authApi.login(username, password);
      const tokenData = unwrapApiData<TokenData>(res);
      if (!tokenData?.access_token || !tokenData.user) {
        throw new Error('登录服务响应格式异常，请确认 AIRETEST 后端已启动');
      }
      const t = tokenData.access_token;
      skipNextMeRef.current = true;
      localStorage.setItem(TOKEN_KEY, t);
      setToken(t);
      setUser(tokenData.user);
    },
    []
  );

  const changePassword = useCallback(
    async (oldPassword: string, newPassword: string) => {
      const res = await authApi.changePassword({
        old_password: oldPassword,
        new_password: newPassword,
      });
      const data = unwrapApiData<{
        message: string;
        access_token: string;
        user: UserInfo;
      }>(res);
      if (data?.access_token) {
        localStorage.setItem(TOKEN_KEY, data.access_token);
        setToken(data.access_token);
        skipNextMeRef.current = true;
      }
      if (data?.user) {
        setUser(data.user);
      }
      return data?.message || '密码修改成功';
    },
    []
  );

  return (
    <AuthContext.Provider value={{ user, token, loading, login, logout, refreshUser, changePassword }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth 必须在 AuthProvider 内部使用');
  }
  return ctx;
}
