export type TextDiffKind = 'same' | 'added' | 'removed';

export interface TextDiffLine {
  kind: TextDiffKind;
  leftNumber?: number;
  rightNumber?: number;
  text: string;
}

export interface TextDiffResult {
  lines: TextDiffLine[];
  added: number;
  removed: number;
  unchanged: number;
  algorithm?: 'lcs' | 'linear';
}

export const MAX_LCS_MATRIX_CELLS = 1_000_000;
const LINEAR_LOOKAHEAD_WINDOW = 64;

/** 文本对比选项：只影响「比较输入」，不改变输出的渲染结构。 */
export interface TextDiffOptions {
  /** 忽略每行行尾空白（空格 / 制表符）。 */
  ignoreTrailingWhitespace?: boolean;
  /** 忽略空行（含纯空白行）；行号仍按原文行号计。 */
  ignoreBlankLines?: boolean;
  /** 忽略大小写。 */
  ignoreCase?: boolean;
}

interface NormalizedLine {
  /** 原始行文本，用于展示。 */
  text: string;
  /** 归一化后的比较键。 */
  key: string;
  /** 原文行号（从 1 开始）。 */
  number: number;
}

function splitLines(text: string): string[] {
  if (text === '') return [];
  return text.replace(/\r\n?/g, '\n').split('\n');
}

function normalizeLines(text: string, options: TextDiffOptions): NormalizedLine[] {
  const result: NormalizedLine[] = [];
  splitLines(text).forEach((line, index) => {
    const withoutTrailing = options.ignoreTrailingWhitespace
      ? line.replace(/\s+$/, '')
      : line;
    if (options.ignoreBlankLines && withoutTrailing.trim() === '') return;
    result.push({
      text: line,
      key: options.ignoreCase ? withoutTrailing.toLowerCase() : withoutTrailing,
      number: index + 1,
    });
  });
  return result;
}

function computeLcsMiddle(
  leftLines: NormalizedLine[],
  rightLines: NormalizedLine[]
): TextDiffLine[] {
  const rows = leftLines.length;
  const columns = rightLines.length;
  const stride = columns + 1;
  const table = new Int32Array((rows + 1) * stride);

  for (let i = rows - 1; i >= 0; i -= 1) {
    const rowOffset = i * stride;
    const nextRowOffset = (i + 1) * stride;
    const leftKey = leftLines[i].key;
    for (let j = columns - 1; j >= 0; j -= 1) {
      table[rowOffset + j] =
        leftKey === rightLines[j].key
          ? table[nextRowOffset + j + 1] + 1
          : Math.max(table[nextRowOffset + j], table[rowOffset + j + 1]);
    }
  }

  const lines: TextDiffLine[] = [];
  let i = 0;
  let j = 0;

  while (i < rows && j < columns) {
    if (leftLines[i].key === rightLines[j].key) {
      lines.push({
        kind: 'same',
        leftNumber: leftLines[i].number,
        rightNumber: rightLines[j].number,
        text: leftLines[i].text,
      });
      i += 1;
      j += 1;
    } else if (table[(i + 1) * stride + j] >= table[i * stride + j + 1]) {
      lines.push({ kind: 'removed', leftNumber: leftLines[i].number, text: leftLines[i].text });
      i += 1;
    } else {
      lines.push({ kind: 'added', rightNumber: rightLines[j].number, text: rightLines[j].text });
      j += 1;
    }
  }

  while (i < rows) {
    lines.push({ kind: 'removed', leftNumber: leftLines[i].number, text: leftLines[i].text });
    i += 1;
  }

  while (j < columns) {
    lines.push({ kind: 'added', rightNumber: rightLines[j].number, text: rightLines[j].text });
    j += 1;
  }

  return lines;
}

function findNextIndexAtOrAfter(positions: number[], minIndex: number): number {
  let lo = 0;
  let hi = positions.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (positions[mid] >= minIndex) {
      ans = positions[mid];
      hi = mid - 1;
    } else {
      lo = mid + 1;
    }
  }
  return ans;
}

function computeLinearMiddle(
  leftLines: NormalizedLine[],
  rightLines: NormalizedLine[]
): TextDiffLine[] {
  const rightIndex = new Map<string, number[]>();
  for (let j = 0; j < rightLines.length; j += 1) {
    const key = rightLines[j].key;
    const list = rightIndex.get(key);
    if (list) list.push(j);
    else rightIndex.set(key, [j]);
  }

  const lines: TextDiffLine[] = [];
  let i = 0;
  let j = 0;

  while (i < leftLines.length && j < rightLines.length) {
    if (leftLines[i].key === rightLines[j].key) {
      lines.push({
        kind: 'same',
        leftNumber: leftLines[i].number,
        rightNumber: rightLines[j].number,
        text: leftLines[i].text,
      });
      i += 1;
      j += 1;
      continue;
    }

    let bestLeft = -1;
    let bestRight = -1;
    let bestDist = Infinity;
    const maxI = Math.min(leftLines.length, i + LINEAR_LOOKAHEAD_WINDOW);

    for (let li = i; li < maxI; li += 1) {
      const positions = rightIndex.get(leftLines[li].key);
      if (!positions) continue;
      const rj = findNextIndexAtOrAfter(positions, j);
      if (rj === -1 || rj - j >= LINEAR_LOOKAHEAD_WINDOW) continue;
      const dist = li - i + (rj - j);
      if (dist < bestDist) {
        bestDist = dist;
        bestLeft = li;
        bestRight = rj;
        if (dist === 1) break;
      }
    }

    if (bestLeft === -1) {
      lines.push({ kind: 'removed', leftNumber: leftLines[i].number, text: leftLines[i].text });
      lines.push({ kind: 'added', rightNumber: rightLines[j].number, text: rightLines[j].text });
      i += 1;
      j += 1;
      continue;
    }

    while (i < bestLeft) {
      lines.push({ kind: 'removed', leftNumber: leftLines[i].number, text: leftLines[i].text });
      i += 1;
    }
    while (j < bestRight) {
      lines.push({ kind: 'added', rightNumber: rightLines[j].number, text: rightLines[j].text });
      j += 1;
    }
  }

  while (i < leftLines.length) {
    lines.push({ kind: 'removed', leftNumber: leftLines[i].number, text: leftLines[i].text });
    i += 1;
  }

  while (j < rightLines.length) {
    lines.push({ kind: 'added', rightNumber: rightLines[j].number, text: rightLines[j].text });
    j += 1;
  }

  return lines;
}

/**
 * 逐行对比两段文本（先裁剪公共前后缀；小规模用 LCS 扁平 Int32Array，大规模自动回退线性空间对齐）。
 *
 * @param left 原始文本
 * @param right 目标文本
 * @param options 可选对比选项；缺省时行为与无选项版本完全一致
 */
export function diffTextLines(
  left: string,
  right: string,
  options: TextDiffOptions = {}
): TextDiffResult {
  const leftLines = normalizeLines(left, options);
  const rightLines = normalizeLines(right, options);

  let prefix = 0;
  const minLen = Math.min(leftLines.length, rightLines.length);
  while (prefix < minLen && leftLines[prefix].key === rightLines[prefix].key) {
    prefix += 1;
  }

  let suffix = 0;
  while (
    suffix < leftLines.length - prefix &&
    suffix < rightLines.length - prefix &&
    leftLines[leftLines.length - 1 - suffix].key ===
      rightLines[rightLines.length - 1 - suffix].key
  ) {
    suffix += 1;
  }

  const prefixLines: TextDiffLine[] = [];
  for (let i = 0; i < prefix; i += 1) {
    prefixLines.push({
      kind: 'same',
      leftNumber: leftLines[i].number,
      rightNumber: rightLines[i].number,
      text: leftLines[i].text,
    });
  }

  const midLeft = leftLines.slice(prefix, leftLines.length - suffix);
  const midRight = rightLines.slice(prefix, rightLines.length - suffix);
  const useLinear = midLeft.length * midRight.length > MAX_LCS_MATRIX_CELLS;
  const algorithm: 'lcs' | 'linear' = useLinear ? 'linear' : 'lcs';
  const middleLines = useLinear
    ? computeLinearMiddle(midLeft, midRight)
    : computeLcsMiddle(midLeft, midRight);

  const suffixLines: TextDiffLine[] = [];
  for (let k = suffix; k > 0; k -= 1) {
    const l = leftLines[leftLines.length - k];
    const r = rightLines[rightLines.length - k];
    suffixLines.push({
      kind: 'same',
      leftNumber: l.number,
      rightNumber: r.number,
      text: l.text,
    });
  }

  const lines = prefixLines.concat(middleLines, suffixLines);
  let added = 0;
  let removed = 0;
  let unchanged = 0;
  for (const line of lines) {
    if (line.kind === 'added') added += 1;
    else if (line.kind === 'removed') removed += 1;
    else unchanged += 1;
  }

  return {
    lines,
    added,
    removed,
    unchanged,
    algorithm,
  };
}

/** 行内字符差异片段：changed 为 true 的部分即差异字符。 */
export interface InlineDiffSegment {
  text: string;
  changed: boolean;
}

/** 一对「修改行」的行内差异：左侧（删除方）与右侧（新增方）各一组片段。 */
export interface InlineCharDiff {
  left: InlineDiffSegment[];
  right: InlineDiffSegment[];
}

export interface InlineDiffOptions {
  /** 忽略大小写：大小写不同的字符不视为差异。 */
  ignoreCase?: boolean;
}

function buildSegments(
  text: string,
  changedStart: number,
  changedEnd: number
): InlineDiffSegment[] {
  const segments: InlineDiffSegment[] = [];
  if (changedStart > 0) {
    segments.push({ text: text.slice(0, changedStart), changed: false });
  }
  if (changedEnd > changedStart) {
    segments.push({ text: text.slice(changedStart, changedEnd), changed: true });
  }
  if (changedEnd < text.length) {
    segments.push({ text: text.slice(changedEnd), changed: false });
  }
  return segments;
}

/**
 * 两个等长语义行的行内字符差异（前缀 / 后缀公共部分保持不变，中间记为差异）。
 *
 * 典型用途：把「一对修改行（一删一增）」中真正变化的字符高亮出来，
 * 效果等价于 GitHub diff 的行内高亮。
 */
export function diffCharsInline(
  left: string,
  right: string,
  options: InlineDiffOptions = {}
): InlineCharDiff {
  const charsEqual = (a: string, b: string) =>
    options.ignoreCase
      ? a.toLowerCase() === b.toLowerCase()
      : a === b;

  const maxPrefix = Math.min(left.length, right.length);
  let start = 0;
  while (start < maxPrefix && charsEqual(left[start], right[start])) {
    start += 1;
  }

  let endLeft = left.length;
  let endRight = right.length;
  while (endLeft > start && endRight > start && charsEqual(left[endLeft - 1], right[endRight - 1])) {
    endLeft -= 1;
    endRight -= 1;
  }

  return {
    left: buildSegments(left, start, endLeft),
    right: buildSegments(right, start, endRight),
  };
}
