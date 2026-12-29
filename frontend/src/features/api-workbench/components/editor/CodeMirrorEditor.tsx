import { useMemo } from 'react';
import CodeMirror from '@uiw/react-codemirror';
import { json } from '@codemirror/lang-json';
import { python } from '@codemirror/lang-python';
import {
  Decoration,
  EditorView,
  MatchDecorator,
  ViewPlugin,
  hoverTooltip,
  type DecorationSet,
  type ViewUpdate,
} from '@codemirror/view';
import type { Extension } from '@codemirror/state';
import type { VariableMapEntry } from '../../store/types';

export type CodeMirrorLanguage =
  | 'json'
  | 'python'
  | 'text'
  | 'xml'
  | 'html'
  | 'graphql';

export interface CodeMirrorEditorProps {
  value: string;
  onChange?: (value: string) => void;
  language?: CodeMirrorLanguage;
  readOnly?: boolean;
  placeholder?: string;
  minHeight?: string;
  maxHeight?: string;
  variableMap?: Record<string, VariableMapEntry>;
  onKeyDown?: (event: KeyboardEvent) => void;
  'data-testid'?: string;
}

const VARIABLE_PATTERN = /\{\{\s*([A-Za-z_][\w.-]*)\s*\}\}/g;

function createVariableHighlighter(variableMap?: Record<string, VariableMapEntry>): Extension {
  const decorator = new MatchDecorator({
    regexp: VARIABLE_PATTERN,
    decoration: (match) => {
      const name = match[1];
      const entry = variableMap?.[name];
      const isDefined = Boolean(entry && entry.referenceable);
      return Decoration.mark({
        class: isDefined ? 'wb-cm-var-defined' : 'wb-cm-var-undefined',
      });
    },
  });

  const plugin = ViewPlugin.fromClass(
    class {
      decorations: DecorationSet;
      constructor(view: EditorView) {
        this.decorations = decorator.createDeco(view);
      }
      update(update: ViewUpdate) {
        if (update.docChanged || update.viewportChanged) {
          this.decorations = decorator.updateDeco(update, this.decorations);
        }
      }
    },
    { decorations: (v) => v.decorations }
  );

  const tooltip = hoverTooltip((view, pos) => {
    const line = view.state.doc.lineAt(pos);
    const relPos = pos - line.from;
    const regex = /\{\{\s*([A-Za-z_][\w.-]*)\s*\}\}/g;
    let found: RegExpExecArray | null;
    while ((found = regex.exec(line.text)) !== null) {
      const start = found.index;
      const end = start + found[0].length;
      if (relPos >= start && relPos <= end) {
        const name = found[1];
        const entry = variableMap?.[name];
        return {
          pos: line.from + start,
          end: line.from + end,
          above: true,
          create() {
            const dom = document.createElement('div');
            dom.className = 'wb-cm-var-tooltip';
            if (entry && entry.referenceable) {
              const title = document.createElement('div');
              title.style.fontWeight = '600';
              title.style.color = '#a5b4fc';
              title.textContent = `${name} (${entry.sourceLabel})`;
              const value = document.createElement('div');
              value.style.marginTop = '2px';
              value.textContent = entry.value || '(空字符串)';
              dom.appendChild(title);
              dom.appendChild(value);
            } else {
              const title = document.createElement('div');
              title.style.fontWeight = '600';
              title.style.color = '#fca5a5';
              title.textContent = `未定义变量：${name}`;
              const hint = document.createElement('div');
              hint.style.marginTop = '2px';
              hint.style.color = '#cbd5e1';
              hint.textContent =
                entry?.note || '请在当前环境、工作空间或全局变量中配置该变量';
              dom.appendChild(title);
              dom.appendChild(hint);
            }
            return { dom };
          },
        };
      }
    }
    return null;
  });

  return [plugin, tooltip];
}

export default function CodeMirrorEditor({
  value,
  onChange,
  language = 'text',
  readOnly = false,
  placeholder,
  minHeight = '160px',
  maxHeight = '420px',
  variableMap,
  onKeyDown,
  'data-testid': testId,
}: CodeMirrorEditorProps) {
  const extensions = useMemo<Extension[]>(() => {
    const list: Extension[] = [EditorView.lineWrapping];
    if (language === 'json') list.push(json());
    if (language === 'python') list.push(python());
    if (variableMap) {
      list.push(createVariableHighlighter(variableMap));
    }
    if (onKeyDown) {
      list.push(
        EditorView.domEventHandlers({
          keydown: (event) => {
            onKeyDown(event);
            return false;
          },
        })
      );
    }
    return list;
  }, [language, onKeyDown, variableMap]);

  return (
    <div className="wb-cm-wrapper" data-testid={testId}>
      <CodeMirror
        value={value}
        onChange={onChange}
        extensions={extensions}
        editable={!readOnly}
        readOnly={readOnly}
        placeholder={placeholder}
        minHeight={minHeight}
        maxHeight={maxHeight}
        basicSetup={{
          lineNumbers: true,
          foldGutter: language === 'json' || language === 'python',
          highlightActiveLine: !readOnly,
          bracketMatching: true,
          closeBrackets: !readOnly,
          autocompletion: !readOnly,
        }}
      />
    </div>
  );
}
