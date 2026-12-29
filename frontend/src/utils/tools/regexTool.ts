export interface RegexMatch {
  index: number;
  value: string;
  groups: string[];
  namedGroups: Record<string, string>;
}

export interface RegexEvaluation {
  valid: boolean;
  error?: string;
  matches: RegexMatch[];
}

export const MAX_REGEX_INPUT_LENGTH = 200_000;
export const MAX_REGEX_TIME_MS = 150;

/**
 * 静态检测常见灾难性回溯（嵌套量词）模式，避免主线程卡死。
 * 例：(a+)+、([a-z]+)*、(a|aa)+、(a{1,})+ 等。
 */
function hasDangerousNestedQuantifier(pattern: string): boolean {
  let inCharClass = false;
  let escaped = false;
  const groupStack: Array<{ hasQuantifier: boolean; hasAlternation: boolean }> = [];

  for (let i = 0; i < pattern.length; i += 1) {
    const ch = pattern[i];
    if (escaped) {
      escaped = false;
      continue;
    }
    if (ch === '\\') {
      escaped = true;
      continue;
    }
    if (inCharClass) {
      if (ch === ']') inCharClass = false;
      continue;
    }
    if (ch === '[') {
      inCharClass = true;
      continue;
    }
    if (ch === '(') {
      groupStack.push({ hasQuantifier: false, hasAlternation: false });
      continue;
    }
    if (ch === '|') {
      if (groupStack.length > 0) {
        groupStack[groupStack.length - 1].hasAlternation = true;
      }
      continue;
    }
    if (ch === ')') {
      const closed = groupStack.pop();
      const next = pattern[i + 1];
      const nextIsRepeat = next === '+' || next === '*' || isOpenEndedBrace(pattern, i + 1);
      if (closed && nextIsRepeat && (closed.hasQuantifier || closed.hasAlternation)) {
        return true;
      }
      if (closed && groupStack.length > 0 && closed.hasQuantifier) {
        groupStack[groupStack.length - 1].hasQuantifier = true;
      }
      continue;
    }
    if (ch === '+' || ch === '*' || isOpenEndedBrace(pattern, i)) {
      if (groupStack.length > 0) {
        groupStack[groupStack.length - 1].hasQuantifier = true;
      }
    }
  }
  return false;
}

function isOpenEndedBrace(pattern: string, index: number): boolean {
  if (pattern[index] !== '{') return false;
  const close = pattern.indexOf('}', index + 1);
  if (close === -1) return false;
  const body = pattern.slice(index + 1, close);
  return /^\d+,(?:\d+)?$/.test(body);
}

export function evaluateRegex(
  pattern: string,
  flags: string,
  text: string
): RegexEvaluation {
  if (pattern === '') {
    return { valid: true, matches: [] };
  }

  let regex: RegExp;
  try {
    regex = new RegExp(pattern, flags);
  } catch (error) {
    return {
      valid: false,
      error: error instanceof Error ? error.message : '正则表达式无效',
      matches: [],
    };
  }

  if (text.length > MAX_REGEX_INPUT_LENGTH) {
    return {
      valid: false,
      error: '待匹配文本过长（超过 200,000 字符），请精简后重试',
      matches: [],
    };
  }

  if (hasDangerousNestedQuantifier(pattern)) {
    return {
      valid: false,
      error: '检测到可能导致回溯卡顿的嵌套量词，请简化表达式',
      matches: [],
    };
  }

  if (text === '') {
    return { valid: true, matches: [] };
  }

  const matches: RegexMatch[] = [];
  if (!regex.global) {
    const match = regex.exec(text);
    if (match) {
      matches.push({
        index: match.index,
        value: match[0],
        groups: match.slice(1).map((group) => group ?? ''),
        namedGroups: match.groups ? { ...match.groups } : {},
      });
    }
    return { valid: true, matches };
  }

  const startedAt = Date.now();
  let match: RegExpExecArray | null = regex.exec(text);
  let guard = 0;

  while (match && guard < 10000) {
    if (Date.now() - startedAt > MAX_REGEX_TIME_MS) {
      return {
        valid: false,
        error: '正则执行超时，请简化表达式',
        matches,
      };
    }
    matches.push({
      index: match.index,
      value: match[0],
      groups: match.slice(1).map((group) => group ?? ''),
      namedGroups: match.groups ? { ...match.groups } : {},
    });
    if (match[0] === '') regex.lastIndex += 1;
    match = regex.exec(text);
    guard += 1;
  }

  return { valid: true, matches };
}

export function replaceRegex(
  pattern: string,
  flags: string,
  text: string,
  replacement: string
): string {
  if (pattern === '') return text;
  if (text.length > MAX_REGEX_INPUT_LENGTH) return text;
  if (hasDangerousNestedQuantifier(pattern)) return text;
  return text.replace(new RegExp(pattern, flags), replacement);
}

/** 高亮预览片段：matched 为 true 的片段即命中部分。 */
export interface RegexHighlightSegment {
  text: string;
  matched: boolean;
}

/**
 * 依据 evaluateRegex 的匹配结果把原文切分为「命中 / 未命中」片段，
 * 供正则测试页渲染高亮预览；片段顺序拼接后与原文完全一致。
 *
 * 对越界 / 零长度的历史匹配做了防御，保证任何输入都不抛错。
 */
export function buildHighlightSegments(
  text: string,
  matches: RegexMatch[]
): RegexHighlightSegment[] {
  const segments: RegexHighlightSegment[] = [];
  let cursor = 0;

  for (const match of matches) {
    const start = Math.max(0, Math.min(match.index, text.length));
    const end = Math.max(
      start,
      Math.min(match.index + match.value.length, text.length)
    );
    if (start > cursor) {
      segments.push({ text: text.slice(cursor, start), matched: false });
    }
    if (end > start) {
      segments.push({ text: text.slice(start, end), matched: true });
    }
    cursor = Math.max(cursor, end);
  }

  if (cursor < text.length) {
    segments.push({ text: text.slice(cursor), matched: false });
  }

  return segments;
}
