import type { ReactNode } from 'react';
import { Button, Result } from 'antd';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';

export interface RequireAdminRouteProps {
  permission?: string;
  children: ReactNode;
}

export default function RequireAdminRoute({
  permission,
  children,
}: RequireAdminRouteProps) {
  const { user, loading } = useAuth();
  const navigate = useNavigate();

  if (loading) {
    return null;
  }

  const allowed = Boolean(
    user?.is_superuser ||
      (permission &&
        user?.roles?.some(
          (role) =>
            role.is_active !== false &&
            Array.isArray(role.permissions) &&
            (role.permissions.includes('*') ||
              role.permissions.includes(permission))
        ))
  );

  if (!allowed) {
    return (
      <Result
        status="403"
        title="无权访问"
        subTitle="当前账号缺少访问此管理页面所需的权限"
        extra={
          <Button
            type="primary"
            onClick={() => navigate('/dashboard', { replace: true })}
          >
            返回仪表盘
          </Button>
        }
      />
    );
  }

  return <>{children}</>;
}
