import { useState, useEffect } from 'react';
import {
  Avatar,
  Button,
  ConfigProvider,
  Drawer,
  Dropdown,
  Grid,
  Layout,
  Menu,
  Select,
  Space,
  theme,
} from 'antd';
import { useAuth } from '../contexts/AuthContext';
import { useWorkspace } from '../contexts/WorkspaceContext';
import {
  EnvironmentOutlined,
  LogoutOutlined,
  MenuOutlined,
  ProjectOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { useLocation, useNavigate, Navigate } from 'react-router-dom';
import zhCN from 'antd/locale/zh_CN';
import PageTabs from './PageTabs';
import ChangePasswordModal from './ChangePasswordModal';
import KeepAliveOutlet from './KeepAliveOutlet';
import { usePageTabs } from '../contexts/PageTabsContext';
import {
  allNavigationItems,
  findNavigationItemByPath,
  getNavigationItems,
  getOpenKeys,
  resolveAppMode,
} from './navigation';

const { Header, Sider, Content } = Layout;

const appMode = resolveAppMode(import.meta.env.VITE_AIRETEST_MODE);
const menuItems = getNavigationItems(appMode);
const FULL_BLEED_PATHS = new Set(['/api-workbench']);

export default function AppLayout() {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const screens = Grid.useBreakpoint();
  const isMobile = screens.md === false;
  const isFullBleed = FULL_BLEED_PATHS.has(location.pathname) && !isMobile;
  const { token: themeToken } = theme.useToken();
  const { user, logout, loading } = useAuth();
  const { keepAliveRef } = usePageTabs();
  const {
    projects,
    environments,
    selectedProjectId,
    selectedEnvironmentId,
    setSelectedProjectId,
    setSelectedEnvironmentId,
    loading: workspaceLoading,
  } = useWorkspace();
  const [changePasswordOpen, setChangePasswordOpen] = useState(false);
  const [openKeys, setOpenKeys] = useState<string[]>(() =>
    getOpenKeys(menuItems, location.pathname)
  );

  // 路径变化时，确保对应 SubMenu 展开（保留用户已展开的其他 SubMenu）
  // 注意：所有 hooks 必须在条件 return 之前调用，否则违反 React Hooks 规则
  useEffect(() => {
    const pathOpen = getOpenKeys(menuItems, location.pathname);
    setOpenKeys((prev) => {
      const merged = new Set(prev);
      pathOpen.forEach((k) => merged.add(k));
      return Array.from(merged);
    });
  }, [location.pathname]);

  useEffect(() => {
    if (!isMobile) {
      setMobileMenuOpen(false);
    }
  }, [isMobile]);

  // 认证守卫：加载中显示空白，加载完成且未登录才跳转
  if (loading) return null;
  if (!user) {
    return <Navigate to="/login" replace />;
  }

  const selectedItem = findNavigationItemByPath(
    allNavigationItems,
    location.pathname
  );
  const selectedKeys = selectedItem ? [selectedItem.key] : [];
  const handleMenuClick = (key: string) => {
    navigate(key);
    setMobileMenuOpen(false);
  };

  const menu = (
    <Menu
      theme="dark"
      mode="inline"
      selectedKeys={selectedKeys}
      openKeys={openKeys}
      onOpenChange={(keys) => setOpenKeys(keys)}
      items={menuItems}
      onClick={({ key }) => handleMenuClick(key)}
      data-testid="sidebar-menu"
      style={{ borderInlineEnd: 0 }}
    />
  );

  const brand = (
    <div
      style={{
        height: 48,
        margin: 16,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        color: '#fff',
        fontSize: collapsed && !isMobile ? 16 : 15,
        fontWeight: 700,
        whiteSpace: 'nowrap',
        overflow: 'hidden',
      }}
    >
      {collapsed && !isMobile ? 'AI' : 'AI 测试平台'}
    </div>
  );

  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: '#4f46e5',
          colorSuccess: '#059669',
          colorWarning: '#d97706',
          colorError: '#dc2626',
          colorInfo: '#0891b2',
          borderRadius: 8,
          fontSize: 14,
          fontFamily: "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
        },
        components: {
          Menu: {
            darkItemBg: '#0f172a',
            darkSubMenuItemBg: '#0f172a',
            darkItemSelectedBg: '#1e293b',
            darkItemHoverBg: '#1e293b',
            darkItemHoverColor: '#e2e8f0',
          },
          Card: {
            colorBorderSecondary: '#e5e7eb',
            borderRadiusLG: 12,
          },
          Table: {
            headerBg: '#f9fafb',
            headerColor: '#6b7280',
            rowHoverBg: '#f9fafb',
            borderColor: '#f3f4f6',
          },
          Tag: {
            defaultBg: '#f3f4f6',
            borderRadiusSM: 6,
          },
          Button: {
            borderRadius: 8,
          },
        },
      }}
    >
      <Layout style={{ minHeight: '100vh' }}>
        {!isMobile && (
          <Sider
            collapsible
            collapsed={collapsed}
            onCollapse={setCollapsed}
            style={{
              overflow: 'auto',
              height: '100vh',
              position: 'fixed',
              left: 0,
              top: 0,
              bottom: 0,
            }}
          >
            {brand}
            {menu}
          </Sider>
        )}
        <Drawer
          placement="left"
          open={isMobile && mobileMenuOpen}
          onClose={() => setMobileMenuOpen(false)}
          closable={false}
          size={260}
          styles={{
            body: { padding: 0, background: '#0f172a' },
            header: { display: 'none' },
          }}
        >
          {brand}
          {menu}
        </Drawer>
        <Layout
          style={{
            marginLeft: isMobile ? 0 : collapsed ? 80 : 200,
            transition: 'all 0.2s',
          }}
        >
          <Header
            className="app-header"
            style={{
              background: themeToken.colorBgContainer,
            }}
          >
            <div className="app-header-primary">
              {isMobile && (
                <Button
                  type="text"
                  icon={<MenuOutlined />}
                  aria-label="打开导航菜单"
                  onClick={() => setMobileMenuOpen(true)}
                />
              )}
              <span className="app-header-title" style={{ fontSize: 16, fontWeight: 600 }}>
                {selectedItem?.label ?? 'AI 测试平台'}
              </span>
            </div>
            <div className="app-workspace-controls" aria-label="当前工作区">
              <div className="app-workspace-field">
                <span className="app-workspace-label" aria-hidden="true">
                  <ProjectOutlined />
                  <span>项目</span>
                </span>
                <Select
                  className="app-workspace-select"
                  aria-label="当前项目"
                  data-testid="workspace-project-select"
                  value={selectedProjectId ?? undefined}
                  placeholder="选择项目"
                  loading={workspaceLoading}
                  disabled={workspaceLoading || projects.length === 0}
                  allowClear
                  showSearch
                  optionFilterProp="label"
                  options={projects.map((project) => ({
                    value: project.id,
                    label: project.name,
                  }))}
                  onChange={(value) => setSelectedProjectId(value ?? null)}
                  notFoundContent={workspaceLoading ? '加载中' : '暂无项目'}
                />
              </div>
              <div className="app-workspace-field">
                <span className="app-workspace-label" aria-hidden="true">
                  <EnvironmentOutlined />
                  <span>环境</span>
                </span>
                <Select
                  className="app-workspace-select"
                  aria-label="当前环境"
                  data-testid="workspace-environment-select"
                  value={selectedEnvironmentId ?? undefined}
                  placeholder="选择环境"
                  loading={workspaceLoading}
                  disabled={workspaceLoading || environments.length === 0}
                  allowClear
                  showSearch
                  optionFilterProp="label"
                  options={environments.map((environment) => ({
                    value: environment.id,
                    label: environment.is_active
                      ? environment.name
                      : `${environment.name}（停用）`,
                    disabled: !environment.is_active,
                  }))}
                  onChange={(value) => setSelectedEnvironmentId(value ?? null)}
                  notFoundContent={workspaceLoading ? '加载中' : '暂无环境'}
                />
              </div>
            </div>
            <Space
              className="app-header-actions"
              size="small"
              align="center"
            >
              <Dropdown
                menu={{
                  items: [
                    {
                      key: 'change-password',
                      label: '修改密码',
                      'data-testid': 'change-password-btn',
                    },
                    {
                      key: 'logout',
                      icon: <LogoutOutlined />,
                      label: '退出登录',
                      'data-testid': 'logout-btn',
                    },
                  ],
                  onClick: ({ key }) => {
                    if (key === 'change-password') {
                      setChangePasswordOpen(true);
                      return;
                    }
                    if (key === 'logout') {
                      logout();
                      navigate('/login', { replace: true });
                    }
                  },
                }}
                placement="bottomRight"
              >
                <Space style={{ cursor: 'pointer' }} data-testid="user-dropdown">
                  <Avatar
                    size="small"
                    icon={<UserOutlined />}
                    style={{ backgroundColor: '#4f46e5' }}
                  />
                  <span className="app-user-name" style={{ fontSize: 14 }}>
                    {user.username}
                    {user.is_superuser && !isMobile && (
                      <span style={{ color: '#4f46e5', marginLeft: 4, fontSize: 12 }}>
                        (管理员)
                      </span>
                    )}
                  </span>
                </Space>
              </Dropdown>
            </Space>
          </Header>
          <Content
            style={{
              margin: isFullBleed ? 0 : isMobile ? 8 : 24,
              padding: 0,
              background: isFullBleed ? '#fff' : '#f9fafb',
              borderRadius: isFullBleed || isMobile ? 0 : 8,
              minHeight: 280,
              minWidth: 0,
              overflow: 'hidden',
            }}
          >
            <PageTabs />
            <div style={{ padding: isFullBleed ? 0 : isMobile ? 12 : 24 }}>
              <KeepAliveOutlet handleRef={keepAliveRef} />
            </div>
          </Content>
        </Layout>
      </Layout>
      <ChangePasswordModal
        open={changePasswordOpen}
        onClose={() => setChangePasswordOpen(false)}
      />
    </ConfigProvider>
  );
}
