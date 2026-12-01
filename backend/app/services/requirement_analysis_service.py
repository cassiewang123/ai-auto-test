"""需求分析服务：结构化输出功能清单 / 界面描述 / 待澄清项.

对应文档「1. 需求分析」。实际项目里需求文档常常描述不充分、业务规则不明确、
异常场景缺失，直接据此写用例容易漏测并返工。本服务把需求正文（含附件文档文本）
交给大模型做结构化分析，输出三部分：

- ``function_items``   功能清单：模块 → 具体功能点
- ``ui_descriptions``  界面描述：页面 → 布局/功能区域/操作入口/交互
- ``clarifications``   待澄清项：描述矛盾、缺失的业务规则、边界未定义

未启用外部 LLM（``LLM_EXTERNAL_ENABLED=false`` 或无 API Key）时，完全由本地
规则引擎产出结果，保证离线可用且数据不外发；分析结果会标注 ``engine``。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.services.llm_client import LLMClient, get_llm_client

ENGINE_RULE = "rule"
ENGINE_LLM = "llm"

# 规则引擎的模块划分依据：需求文档中常见的中文功能域关键词
_MODULE_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("登录与认证", ("登录", "注册", "认证", "密码", "验证码", "令牌", "token", "单点登录", "注销", "退出")),
    ("权限与角色", ("权限", "角色", "授权", "鉴权", "管理员", "超管", "审批", "成员")),
    ("项目管理", ("项目", "工作区", "归档", "删除项目")),
    ("需求管理", ("需求", "分析", "澄清", "用例生成", "测试点")),
    ("知识库", ("知识库", "文档", "分块", "检索", "rag", "索引")),
    ("数据管理", ("导入", "导出", "上传", "下载", "数据", "字段", "列表", "查询", "筛选")),
    ("接口与集成", ("接口", "api", "webhook", "回调", "消息", "通知", "第三方", "集成")),
    ("报表与统计", ("报表", "统计", "图表", "看板", "趋势", "覆盖率")),
    ("系统设置", ("配置", "设置", "参数", "开关", "环境变量", "日志", "审计")),
]

_UI_HINTS = (
    "页面", "界面", "弹窗", "对话框", "抽屉", "表单", "按钮", "入口",
    "菜单", "列表页", "详情页", "导航", "布局", "标签页",
)

# 规则引擎用来发现「需求缺口」的信号词
_VAGUE_WORDS = (
    "等", "等等", "类似", "若干", "适当", "合理", "尽量", "尽快", "友好",
    "若干条", "相关", "某些", "部分",
)
_RULE_HINTS = (
    "长度", "字符", "格式", "上限", "下限", "最大", "最小", "必填", "选填",
    "唯一", "校验", "限制", "超时", "有效期", "频率", "次数", "并发",
)
_EXCEPTION_HINTS = ("异常", "失败", "错误", "超时", "重试", "回滚", "中断", "并发", "越权")
_PERMISSION_HINTS = ("权限", "角色", "越权", "未授权", "非成员", "只读", "可见")
_DATA_HINTS = ("删除", "级联", "关联", "置空", "保留", "历史", "版本")

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;\n])")


@dataclass
class RequirementAnalysisResult:
    """一次需求分析的结果."""

    engine: str
    function_items: list[dict[str, Any]] = field(default_factory=list)
    ui_descriptions: list[dict[str, Any]] = field(default_factory=list)
    clarifications: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "function_items": self.function_items,
            "ui_descriptions": self.ui_descriptions,
            "clarifications": self.clarifications,
            "markdown": render_markdown(self.function_items, self.ui_descriptions, self.clarifications),
        }


# 附件标记行、「页面参照：」这类短标签、纯 URL、纯符号行都不是功能点
_ATTACHMENT_MARKER_RE = re.compile(r"^【附件[:：].*】$")
_URL_RE = re.compile(r"^https?://\S*$|^cid=[\w\-&=%#]+$", re.I)
# 句子中夹杂的 URL（页内超链接被拆成多行时很常见），整段剔除
_INLINE_URL_RE = re.compile(r"https?://\S+", re.I)
SHORT_LABEL_MAX = 8
# 句子最大长度：超过说明是多个句子被误拼，需要拆开
MAX_SENTENCE_CHARS = 150


def _is_noise_sentence(sentence: str) -> bool:
    """判断一句是否属于不应进入功能清单的噪声片段."""
    text = sentence.strip()
    if not text:
        return True
    if _ATTACHMENT_MARKER_RE.match(text) or _URL_RE.match(text):
        return True
    # 纯符号/数字
    if not re.search(r"[\u4e00-\u9fffA-Za-z]", text):
        return True
    # 「页面参照：」「excel模板如下：」这类只有标签没有内容的短句
    return len(text) <= SHORT_LABEL_MAX + 2 and text.endswith(("：", ":"))


def _strip_urls(sentence: str) -> str:
    """剔除句中的 URL 以及由 URL 查询串拆出的残片（如 cid=...）。"""
    text = _INLINE_URL_RE.sub(" ", sentence)
    # 去掉形如 xxx=yyy&zzz=1 的查询串残片
    text = re.sub(r"\b[a-zA-Z_][\w\-]*=[\w\-&=%#.]*", " ", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def _split_long_sentence(sentence: str) -> list[str]:
    """把误拼过长的句子按句末标点重新切开."""
    if len(sentence) <= MAX_SENTENCE_CHARS:
        return [sentence]
    pieces = [
        p.strip()
        for p in re.split(r"(?<=[。！？；!?;])", sentence)
        if p.strip()
    ]
    return pieces or [sentence]


def _strip_noise_lines(sentence: str) -> str:
    """从句子中剔除行级的噪声片段（附件标记、页码、纯符号行）.

    续行拼接可能把「【附件：x.pdf】」「– 2」这类噪声并进正文，
    因此在拼接之后还要按行再过滤一次。
    """
    kept: list[str] = []
    for raw_line in re.split(r"[\n\r]+", sentence):
        line = raw_line.strip()
        if not line:
            continue
        if _ATTACHMENT_MARKER_RE.match(line):
            continue
        if re.fullmatch(r"[\s–—\-·]*\d{1,4}[\s–—\-·]*", line):
            continue
        if _URL_RE.match(line):
            continue
        if not re.search(r"[\u4e00-\u9fffA-Za-z]", line):
            continue
        kept.append(line)
    return " ".join(kept).strip()


def _sentences(text: str) -> list[str]:
    """把正文拆成句子：过滤噪声、剔除 URL，并把被硬换行截断的半句拼回整句."""
    raw_parts = [
        p.strip(" \t-*#>")
        for p in _SENTENCE_SPLIT_RE.split(text or "")
    ]

    # 先拼接续行：仅当「上一句明显被截断」时才拼接——
    # 上一句未以句末标点结尾，且下一句不是新的条目/标题（不以标签、序号开头），
    # 且拼接后仍不超过单句上限。否则保持独立，避免把整段话拼成一句。
    merged: list[str] = []
    for part in raw_parts:
        if not part:
            continue
        if merged:
            previous = merged[-1]
            previous_open = not previous.endswith(
                ("。", "！", "？", ";", "；", "!", "?")
            )
            starts_new_item = bool(
                re.match(r"^[\w\u4e00-\u9fff]{1,10}\s*[：:]", part)
                or re.match(r"^(?:轨迹序号|序号|页面|换装地|\d+[.、])", part)
                or _ATTACHMENT_MARKER_RE.match(part)
            )
            fits = len(previous) + len(part) <= MAX_SENTENCE_CHARS
            no_url = not _INLINE_URL_RE.search(part) and not _INLINE_URL_RE.search(
                previous
            )
            if previous_open and not starts_new_item and fits and no_url:
                merged[-1] = previous + part
                continue
        merged.append(part)

    result: list[str] = []
    seen: set[str] = set()
    for part in merged:
        cleaned = _strip_noise_lines(_strip_urls(part))
        for piece in _split_long_sentence(cleaned):
            if len(piece) < 4 or _is_noise_sentence(piece):
                continue
            # 同一句可能同时来自需求描述与附件正文，去重避免功能清单重复
            key = re.sub(r"\s+", "", piece)
            if key in seen:
                continue
            seen.add(key)
            result.append(piece)
    return result


def _clean_point(sentence: str, max_length: int = 120) -> str:
    point = re.sub(r"\s+", " ", sentence).strip(" ，。；;、")
    return point[:max_length]


def _split_modules(title: str, text: str) -> dict[str, list[str]]:
    """按关键词把句子归入功能模块."""
    modules: dict[str, list[str]] = {title or "通用功能": []}
    for sentence in _sentences(text):
        lowered = sentence.lower()
        matched = False
        for module, keywords in _MODULE_RULES:
            if any(keyword in lowered for keyword in keywords):
                modules.setdefault(module, []).append(_clean_point(sentence))
                matched = True
                break
        if not matched:
            modules.setdefault(title or "通用功能", []).append(_clean_point(sentence))

    # 去掉空模块，并限制每模块条目数，避免规则引擎产出过长清单
    return {
        module: points[:12]
        for module, points in modules.items()
        if points
    }


def _extract_ui_descriptions(text: str) -> list[dict[str, str]]:
    """从含界面线索的句子中整理界面描述."""
    descriptions: list[dict[str, str]] = []
    seen: set[str] = set()
    for sentence in _sentences(text):
        lowered = sentence.lower()
        if not any(hint in lowered for hint in _UI_HINTS):
            continue
        # 页面归属：优先「XX页/XX弹窗」这样的显式说法
        page_match = re.search(r"([\u4e00-\u9fa5A-Za-z0-9]{2,20})(页面|页|弹窗|对话框|抽屉)", sentence)
        page = page_match.group(0) if page_match else "全局交互"
        if page in seen:
            continue
        seen.add(page)
        descriptions.append(
            {
                "page": page,
                "description": _clean_point(sentence, 200),
            }
        )
    return descriptions[:15]


def _extract_clarifications(title: str, text: str) -> list[dict[str, str]]:
    """识别需求中的模糊表述与缺失项，生成待澄清问题."""
    items: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(question: str, reason: str) -> None:
        key = question[:40]
        if key in seen:
            return
        seen.add(key)
        items.append({"question": question, "reason": reason})

    sentences = _sentences(text)

    for sentence in sentences:
        lowered = sentence.lower()
        if any(word in lowered for word in _VAGUE_WORDS):
            add(
                f"「{_clean_point(sentence, 60)}」中的模糊表述具体指什么？",
                "需求使用了模糊描述，无法据此设计可验证的断言",
            )
        if any(hint in lowered for hint in _RULE_HINTS):
            continue

    # 全局缺项扫描：规则/异常/权限/数据一致性四类，缺哪类就提示哪类
    joined = "\n".join(sentences).lower()
    if not any(hint in joined for hint in _RULE_HINTS):
        add(
            f"「{title}」的字段校验规则是什么（长度、字符集、必填、唯一性）？",
            "需求未定义校验规则，边界值用例无法确定预期结果",
        )
    if not any(hint in joined for hint in _EXCEPTION_HINTS):
        add(
            f"「{title}」在异常场景下（超时、失败、并发）期望的表现是什么？",
            "需求缺少异常与失败处理约定，异常场景用例无法落地",
        )
    if not any(hint in joined for hint in _PERMISSION_HINTS):
        add(
            f"「{title}」的访问权限如何控制，非授权用户访问应返回什么？",
            "需求未定义权限边界，越权场景用例缺少判定标准",
        )
    if not any(hint in joined for hint in _DATA_HINTS):
        add(
            f"「{title}」关联数据删除或变更时的处理约定是什么（置空/级联/禁止）？",
            "需求未定义数据关联处理，数据一致性用例缺少依据",
        )
    add(
        f"「{title}」是否需要与知识库中的技术/业务文档保持一致？如有冲突以哪份为准？",
        "提交前确认业务口径，避免测试结论与产品定义不一致",
    )
    return items[:12]


def analyze_by_rules(
    title: str, text: str, knowledge_context: str = ""
) -> RequirementAnalysisResult:
    """规则引擎分析：不依赖 LLM，离线可用的兜底实现."""
    source = text or ""
    if knowledge_context:
        # 知识库上下文参与模块归类，但不进入功能清单正文
        source = f"{source}\n{knowledge_context}"

    modules = _split_modules(title, source)
    function_items = [
        {"module": module, "points": points}
        for module, points in modules.items()
    ][:10]

    return RequirementAnalysisResult(
        engine=ENGINE_RULE,
        function_items=function_items,
        ui_descriptions=_extract_ui_descriptions(text),
        clarifications=_extract_clarifications(title, text),
    )


def _parse_llm_payload(content: str) -> dict[str, Any] | None:
    """从模型输出中提取 JSON，容忍 ```json 包裹."""
    text = (content or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.+?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _normalize_list(value: Any, keys: tuple[str, ...]) -> list[dict[str, Any]]:
    """把模型返回的列表结果规整为 dict 列表，丢弃无法识别的项."""
    if not isinstance(value, list):
        return []
    items: list[dict[str, Any]] = []
    for entry in value:
        if isinstance(entry, dict):
            items.append(entry)
        elif isinstance(entry, str) and entry.strip():
            items.append({keys[0]: entry.strip()})
    return items


def analyze_requirement(
    title: str,
    text: str,
    knowledge_context: str = "",
    ai_service: Any | None = None,
    prototype_images: list[str] | None = None,
    fallback_reason: list[str] | None = None,
) -> RequirementAnalysisResult:
    """分析需求：有大模型走大模型（可读页面原型图），否则回退规则引擎.

    为什么走 LLMClient 而不是 AIService._get_llm：
        后者依赖 langchain-openai，而本地环境并未安装，导致「配好了 Key 却
        永远走规则引擎」。LLMClient 用的是已安装的 openai SDK，且支持把
        页面原型图作为多模态输入一起发送。

    ``prototype_images``：图片附件的数据（data URL 或已解码的图片字节），
    会随提示词一起交给模型，让 UI 描述与字段校验来自真实页面而不是猜测。
    """
    client: LLMClient = ai_service or get_llm_client()
    if not client.enabled():
        reason = _llm_unavailable_reason(client)
        if fallback_reason is not None:
            fallback_reason.append(reason)
        return analyze_by_rules(title, text, knowledge_context)

    prompt = build_analysis_prompt(
        title, text, knowledge_context, has_prototype=bool(prototype_images)
    )
    content = client.complete_with_images(prompt, prototype_images)
    payload = _parse_llm_payload(content or "")
    if not payload:
        if fallback_reason is not None:
            fallback_reason.append(
                "大模型未返回有效 JSON（可能被 max_tokens 截断），已回退规则引擎"
            )
        return analyze_by_rules(title, text, knowledge_context)

    function_items = _normalize_list(payload.get("function_items"), ("module",))
    ui_descriptions = _normalize_list(payload.get("ui_descriptions"), ("page",))
    clarifications = _normalize_list(payload.get("clarifications"), ("question",))

    fallback = analyze_by_rules(title, text, knowledge_context)
    # 模型返回空的部分用规则结果补齐，避免界面出现空板块
    return RequirementAnalysisResult(
        engine=ENGINE_LLM,
        function_items=function_items or fallback.function_items,
        ui_descriptions=ui_descriptions or fallback.ui_descriptions,
        clarifications=clarifications or fallback.clarifications,
    )


def _llm_unavailable_reason(client: LLMClient) -> str:
    """说明为什么没用上大模型，便于用户在界面看到原因."""
    enabled = getattr(client.settings, "LLM_EXTERNAL_ENABLED", False)
    has_key = bool(getattr(client.settings, "OPENAI_API_KEY", ""))
    if not enabled and not has_key:
        return "未启用外部模型（LLM_EXTERNAL_ENABLED=false 且未配置 API Key）"
    if not enabled:
        return "外部模型总闸关闭（LLM_EXTERNAL_ENABLED=false）"
    if not has_key:
        return "未配置 API Key（OPENAI_API_KEY 为空）"
    return "大模型不可用"


def build_analysis_prompt(
    title: str, text: str, knowledge_context: str = "", has_prototype: bool = False
) -> str:
    """组装需求分析 Prompt，要求模型输出严格 JSON.

    ``has_prototype`` 为真时说明本次附带了页面原型图，并要求模型把图上
    **看得见的**字段、控件、按钮、校验提示写进界面描述，而不是泛泛而谈
    「页面包含若干输入项」。
    """
    max_source_chars = 12000
    source = (text or "")[:max_source_chars]
    prototype_rules = (
        "\n【本次附带了页面原型截图，请重点执行】\n"
        "5. ui_descriptions 必须基于截图中**真实可见**的元素撰写，逐个列出：\n"
        "   - 页面名称与所在菜单路径（能从截图判断时）\n"
        "   - 每个输入字段的名称、控件类型（文本框/下拉/日期/复选框）、"
        "是否带必填标记（*）\n"
        "   - 按钮及其文案（如「保存」「提交申报」「删除」）\n"
        "   - 表格列名与可见的示例值\n"
        "   - 截图里出现的校验提示、错误文案、状态标签\n"
        "6. 截图中看不清或截断的文字，写进 clarifications 让人确认，不要猜测。\n"
        "7. function_items 应结合截图补充仅靠正文看不出的功能点"
        "（例如页签切换、批量操作、导入导出入口）。\n"
        if has_prototype
        else ""
    )
    prompt = (
        "你是资深测试工程师，请对下面的需求文档做结构化分析，"
        "输出严格 JSON，不要包含解释文字。\n\n"
        "JSON 结构：\n"
        "{\n"
        '  "function_items": [{"module": "模块名", "points": ["功能点1", "功能点2"]}],\n'
        '  "ui_descriptions": [{"page": "页面名", "description": "布局/功能区域/操作入口/交互行为"}],\n'
        '  "clarifications": [{"question": "待澄清问题", "reason": "为什么要澄清"}]\n'
        "}\n\n"
        "要求：\n"
        "1. 功能清单需覆盖需求提到的全部功能模块与具体功能点；\n"
        "2. 只对涉及页面交互的需求输出界面描述；\n"
        "3. 待澄清项要指出描述不清晰、前后矛盾或缺少业务规则的地方；\n"
        "4. 全部使用中文。\n"
        f"{prototype_rules}\n"
        f"需求标题：{title}\n"
        f"需求正文：\n{source}\n"
    )
    if knowledge_context:
        prompt += f"\n{knowledge_context}\n"
    return prompt


def render_markdown(
    function_items: list[dict[str, Any]],
    ui_descriptions: list[dict[str, Any]],
    clarifications: list[dict[str, Any]],
) -> str:
    """把三部分分析结果渲染为可导出的 Markdown."""
    lines: list[str] = ["## 一、功能清单", ""]
    if not function_items:
        lines.append("_本次分析未识别出功能模块，请补充需求正文后重新分析。_")
    for item in function_items:
        module = item.get("module") or "通用功能"
        lines.append(f"### {module}")
        points = item.get("points") or []
        if isinstance(points, str):
            points = [points]
        for point in points:
            lines.append(f"- {point}")
        lines.append("")

    lines.extend(["## 二、界面描述", ""])
    if not ui_descriptions:
        lines.append("_本次需求未涉及界面交互描述。_")
    for item in ui_descriptions:
        lines.append(f"### {item.get('page') or '全局交互'}")
        description = item.get("description") or ""
        for segment in str(description).splitlines() or [""]:
            if segment.strip():
                lines.append(f"- {segment.strip()}")
        lines.append("")

    lines.extend(["## 三、待澄清项", ""])
    if not clarifications:
        lines.append("_未发现明显待澄清项。_")
    for index, item in enumerate(clarifications, start=1):
        question = item.get("question") or ""
        reason = item.get("reason") or ""
        lines.append(f"{index}. **{question}**")
        if reason:
            lines.append(f"   - 原因：{reason}")
    lines.append("")
    return "\n".join(lines).strip() + "\n"
