import { useState } from 'react';
import { Form, Input, Modal, message } from 'antd';
import { useAuth } from '../contexts/AuthContext';

interface ChangePasswordModalProps {
  open: boolean;
  onClose: () => void;
}

export default function ChangePasswordModal({ open, onClose }: ChangePasswordModalProps) {
  const { changePassword } = useAuth();
  const [form] = Form.useForm();
  const [submitting, setSubmitting] = useState(false);

  async function handleOk() {
    try {
      const values = await form.validateFields();
      setSubmitting(true);
      const msg = await changePassword(values.old_password, values.new_password);
      message.success(msg || '密码修改成功');
      form.resetFields();
      onClose();
    } catch (err: any) {
      if (err?.errorFields) return;
      message.error(err?.message || '修改密码失败');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      title="修改密码"
      open={open}
      onCancel={() => {
        form.resetFields();
        onClose();
      }}
      onOk={() => void handleOk()}
      confirmLoading={submitting}
      okText="确认修改"
      cancelText="取消"
      destroyOnHidden
    >
      <Form form={form} layout="vertical">
        <Form.Item
          name="old_password"
          label="当前密码"
          rules={[{ required: true, message: '请输入当前密码' }]}
        >
          <Input.Password placeholder="请输入当前密码" autoComplete="current-password" />
        </Form.Item>
        <Form.Item
          name="new_password"
          label="新密码"
          rules={[
            { required: true, message: '请输入新密码' },
            { min: 8, message: '新密码至少 8 位' },
            {
              validator: (_, value) =>
                value && !String(value).trim()
                  ? Promise.reject(new Error('新密码不能为纯空白'))
                  : Promise.resolve(),
            },
          ]}
          hasFeedback
        >
          <Input.Password placeholder="至少 8 位，不能为纯空白" autoComplete="new-password" />
        </Form.Item>
        <Form.Item
          name="confirm_password"
          label="确认新密码"
          dependencies={['new_password']}
          rules={[
            { required: true, message: '请再次输入新密码' },
            ({ getFieldValue }) => ({
              validator(_, value) {
                if (!value || getFieldValue('new_password') === value) {
                  return Promise.resolve();
                }
                return Promise.reject(new Error('两次输入的新密码不一致'));
              },
            }),
          ]}
        >
          <Input.Password placeholder="再次输入新密码" autoComplete="new-password" />
        </Form.Item>
      </Form>
    </Modal>
  );
}
