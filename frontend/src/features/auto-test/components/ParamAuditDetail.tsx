import { Button } from 'antd';
import { CheckOutlined, SyncOutlined } from '@ant-design/icons';
import {
  DATA_SOURCE_LABELS,
  ISSUE_CODE_LABELS,
  type ParamFieldDiff,
  type PlanItem,
} from '../types';

interface ParamAuditDetailProps {
  plan: PlanItem;
  synced?: boolean;
  applying?: boolean;
  onApplySingle?: (plan: PlanItem) => void;
}

const DIFF_SYMBOL: Record<ParamFieldDiff['change'], string> = {
  add: '+',
  replace: '~',
  remove: '-',
  rename: '→',
  move: '⇢',
};

function formatVal(value: unknown): string {
  if (value === undefined || value === null) return '-';
  if (typeof value === 'string') return value || '""';
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

export default function ParamAuditDetail({
  plan,
  synced = false,
  applying = false,
  onApplySingle,
}: ParamAuditDetailProps) {
  const audit = plan.param_audit;
  if (!audit) {
    return (
      <div className="at-audit-detail">
        <div className="at-json-pair">
          <div className="at-json-block">
            <div className="at-detail-section-title">请求参数</div>
            <pre>{JSON.stringify(plan.request_data?.params || {}, null, 2)}</pre>
          </div>
          <div className="at-json-block">
            <div className="at-detail-section-title">请求体</div>
            <pre>{JSON.stringify(plan.request_data?.body ?? null, null, 2)}</pre>
          </div>
        </div>
      </div>
    );
  }

  const contract = audit.expected_contract;
  const canApply =
    Boolean(onApplySingle) &&
    !synced &&
    (audit.status === 'mismatch' || audit.field_diffs.length > 0);

  return (
    <div className="at-audit-detail">
      <div className="at-detail-head">
        <span className="at-detail-section-title" style={{ marginBottom: 0 }}>
          传参校验诊断与代码/数据库对照
        </span>
        {synced ? (
          <span className="at-badge is-synced">
            <CheckOutlined /> 已同步到用例
          </span>
        ) : canApply ? (
          <Button
            size="small"
            icon={<SyncOutlined />}
            loading={applying}
            onClick={() => onApplySingle?.(plan)}
          >
            应用修正到此用例
          </Button>
        ) : null}
      </div>

      {audit.issues.length > 0 && (
        <div>
          <div className="at-detail-section-title">
            发现问题（{audit.error_count} 处错误 / {audit.warning_count} 处提示）
          </div>
          <div className="at-issue-list">
            {audit.issues.map((issue, idx) => (
              <div
                key={`${issue.code}-${issue.field}-${idx}`}
                className={`at-issue-row is-${issue.severity}`}
              >
                <span
                  className={`at-badge ${
                    issue.severity === 'error' ? 'is-mismatch' : 'is-warn'
                  }`}
                >
                  {ISSUE_CODE_LABELS[issue.code] || issue.code}
                </span>
                <div>
                  <strong>
                    [{issue.location}] {issue.field}
                  </strong>
                  <span style={{ marginLeft: 8, color: '#475569' }}>
                    {issue.message}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {audit.field_diffs.length > 0 && (
        <div>
          <div className="at-detail-section-title">字段变更对照</div>
          <table className="at-diff-table">
            <thead>
              <tr>
                <th style={{ width: 72 }}>位置</th>
                <th style={{ width: 170 }}>字段</th>
                <th style={{ width: 54 }}>变更</th>
                <th>原传参</th>
                <th>源码修正 + 造数</th>
                <th style={{ width: 96 }}>数据来源</th>
              </tr>
            </thead>
            <tbody>
              {audit.field_diffs.map((diff, idx) => (
                <tr key={`${diff.location}-${diff.field}-${idx}`}>
                  <td>{diff.location}</td>
                  <td style={{ fontFamily: 'monospace' }}>{diff.field}</td>
                  <td>
                    <span className={`at-diff-op is-${diff.change}`}>
                      {DIFF_SYMBOL[diff.change] || diff.change}
                    </span>
                  </td>
                  <td style={{ color: '#64748b' }}>{formatVal(diff.before)}</td>
                  <td style={{ fontWeight: 500 }}>{formatVal(diff.after)}</td>
                  <td>{DATA_SOURCE_LABELS[diff.source] || diff.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="at-json-pair">
        <div className="at-json-block">
          <div className="at-detail-section-title">
            原传参（{audit.original_request.method}）
          </div>
          <pre>{JSON.stringify(audit.original_request, null, 2)}</pre>
        </div>
        <div className="at-json-block">
          <div className="at-detail-section-title">
            修正并造数后（{audit.corrected_request.method}）
          </div>
          <pre>{JSON.stringify(audit.corrected_request, null, 2)}</pre>
        </div>
      </div>

      {contract && (
        <div className="at-contract-meta">
          <span>
            <strong>源码路由：</strong>
            {contract.http_method} {contract.path}
          </span>
          <span>
            <strong>定位：</strong>
            {contract.controller}.{contract.method_name}（{contract.file}
            {contract.line ? `:${contract.line}` : ''}）
          </span>
          <span>
            <strong>关联表：</strong>
            {plan.related_table || '未匹配'}
          </span>
          {contract.body_type_name && (
            <span>
              <strong>请求体类型：</strong>
              {contract.body_type_name}
              {contract.body_is_open ? '（开放对象）' : ''}
            </span>
          )}
          <span>
            <strong>声明字段：</strong>
            Path {contract.path_params.length} / Query {contract.query_params.length} / Body{' '}
            {contract.body_fields.length}
          </span>
        </div>
      )}
    </div>
  );
}
