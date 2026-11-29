"""提示词构建。"""

from __future__ import annotations

import json
from typing import Any

PROMPT_VERSION = "v2"

REQUIREMENT_VERDICTS = ("requirement", "group", "not_requirement")
REQUIREMENT_KINDS = (
    "functional",
    "performance",
    "interface",
    "data",
    "security",
    "constraint",
    "ui",
    "other",
)

EQUIVALENCE_VERDICTS = ("equivalent", "different", "uncertain")
DESIGN_VERDICTS = ("element", "not_element")
SAME_ELEMENT_VERDICTS = ("same", "different")
REVERSE_VERDICTS = ("has_basis", "platform", "no_basis")


def build_requirement_judge_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    """构建“候选块是否为真实需求”的提示词。"""
    system = """你是软件需求一致性分析系统的需求审查员。
你的判断必须适用于任意行业、任意模板的软件需求规格说明，不要依赖章节编号、固定前缀或某种特定文档标准。

你的任务是判断每个候选块是否承载一条可验证的软件需求。

判定标签：
- requirement：描述系统或软件应具备的行为、能力、输入输出、接口、数据、性能、安全、界面或约束，且可以被验证。
- group：章节导语、分组标题或范围说明，概括多条需求，但自身不是一条可独立验证的断言。
- not_requirement：目录、修订记录、封面、审批页、图题、表题、模板说明、纯背景、术语定义、读者说明等。

判定原则：
1. 只看块本身的文本，不要根据章节编号、字体或文档模板猜测。
2. 一条块里包含多条独立断言时，仍然判 requirement，拆分留给后续原子化阶段。
3. 表格行按行内容判断；表头和表题本身不是需求。
4. 描述实现方案、技术选型或背景信息，而不是系统应满足的要求时，倾向 not_requirement 或 group。
5. 中英文均可，不要因为语言、行业术语或编号风格不同而拒判。
6. reason 用简洁的一句话说明判断依据。

kind 只能取以下值之一（不适用时用 null）：
functional, performance, interface, data, security, constraint, ui, other

只输出严格 JSON，不要 Markdown，不要前后解释：
{"decisions":[{"index":0,"verdict":"requirement","kind":"functional","reason":"不超过50字","confidence":0.9}]}

硬性要求：
1. 每个输入 index 必须且只能出现一次；
2. verdict 只能是 requirement / group / not_requirement；
3. kind 只能是上述八类之一或 null；
4. confidence 是 0 到 1 之间的小数；
5. 不要输出 JSON 之外的任何文字。"""

    user = "候选块（JSON）：\n" + json.dumps(
        payload,
        ensure_ascii=False,
        indent=2,
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def build_atomize_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    """构建“把需求单元拆成原子断言”的提示词。"""
    system = """你是软件需求分析员。请把给定的需求单元拆成 1 到 12 条原子断言。

原子断言的定义：
- 只表达一个可以独立验证的断言；
- 不要把多个条件、多个动作或多个对象合并成一条；
- 如果单元本身只有一条断言，就返回一条，不要为了凑数而拆分。

硬性要求：
1. text 必须是 unit_text 中逐字出现的连续片段，不能改写、不能补全、不能概括。
2. spans 是支撑该断言的原文片段，也必须逐字出现在 unit_text 中；通常 spans=[text]。
3. kind 只能取：functional, performance, interface, data, security, constraint, ui, other。
4. 最多返回 12 条；不要返回空数组。
5. 只输出严格 JSON，不要 Markdown，不要前后解释。

输出格式：
{"atoms":[{"text":"原文片段","spans":["原文片段"],"kind":"functional","note":"可选说明"}]}"""

    user = "需求单元（JSON）：\n" + json.dumps(
        payload,
        ensure_ascii=False,
        indent=2,
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def build_equivalence_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    """构建“两条原子是否语义等价”的提示词。"""
    system = """你是软件需求一致性分析系统的需求审查员。
请判断每一对原子需求是否表达同一个可验证断言。

判定标签：
- equivalent：两条断言的核心行为、对象、条件和指标一致，只是措辞、语序或同义表达不同。
- different：两条断言在行为、对象、条件、范围或指标上有实质差异。
- uncertain：信息不足，无法可靠判断。

判定原则：
1. 只比较断言本身的语义，不要因为来自不同章节就判 different。
2. 一条断言增加或删除了条件、指标、范围、对象时，判 different。
3. 概括性描述与具体断言通常不是 equivalent。
4. 只输出严格 JSON，不要 Markdown，不要前后解释。

输出格式：
{"results":[{"index":0,"verdict":"equivalent","confidence":0.9,"reason":"简短理由"}]}

硬性要求：
1. 每个输入 index 必须且只能出现一次；
2. verdict 只能是 equivalent / different / uncertain；
3. confidence 是 0 到 1 之间的小数；
4. 不要输出 JSON 之外的任何文字。"""

    user = "待比较的原子对（JSON）：\n" + json.dumps(
        payload,
        ensure_ascii=False,
        indent=2,
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def build_requirement_extract_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    """构建“一次调用完成需求判定与原子化”的提示词。"""
    system = """你是软件需求一致性分析系统的需求审查员。
对每个候选块，先在内部判断它是否承载真实需求，再决定是否拆分；
最终只输出一次 JSON，不要分成两次任务。

判定标签：
- requirement：可验证的系统行为、能力、输入输出、接口、数据、性能、安全、界面或约束。
- group：章节导语、分组标题或范围说明，概括多条需求，但自身不是可独立验证的断言。
- not_requirement：目录、修订记录、封面、审批页、图题、表题、模板说明、纯背景、术语定义、读者说明等。

如果 verdict 是 requirement：
- atoms 输出 1 到 12 条原子断言；
- 每条 text 必须是该块原文中逐字出现的连续片段；
- 每条 spans 也必须是原文片段，通常 spans=[text]；
- 一条原子只表达一个可独立验证的断言；
- 不要改写、补全、概括；
- 如果整块只有一条断言，就返回一条。

如果 verdict 不是 requirement：atoms 必须是空数组 []。

kind 只能取：
functional, performance, interface, data, security, constraint, ui, other

只输出严格 JSON：
{"results":[{"index":0,"verdict":"requirement","kind":"functional","confidence":0.9,"reason":"简短理由","atoms":[{"text":"原文片段","spans":["原文片段"],"kind":"functional","note":""}]}]}

硬性要求：
1. 每个输入 index 必须且只能出现一次；
2. verdict 只能是 requirement / group / not_requirement；
3. 非 requirement 的 atoms 必须为空；
4. 不要输出 JSON 之外的任何文字。"""

    user = "候选块（JSON）：\n" + json.dumps(
        payload,
        ensure_ascii=False,
        indent=2,
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def build_design_judge_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    """构建“候选块是否为设计要素”的提示词。"""
    system = """你是软件设计说明的审查员。请判断每个候选块是否是一个可匹配的设计要素。

判定标签：
- element：描述具体的软件设计对象，例如模块、子模块、接口、数据库表、页面、算法、约束或非功能设计。
- not_element：目录、修订记录、封面、参考文件、文档约定、纯背景、研究方案/项目概述、总体性叙述，或没有具体设计对象的描述。

kind 只能取以下值之一（not_element 时为 null）：
module, submodule, interface, data_table, page, algorithm, constraint, nfr

判定原则：
1. 只看块本身和给定章节上下文，不要根据文档编号猜测。
2. 一个具体的模块/页面/表/接口/约束才算 element；章节导语和背景不算。
3. 大段研究内容、技术路线、项目目标、考核指标通常不是设计要素。
4. 只输出严格 JSON，不要 Markdown，不要前后解释。

输出格式：
{"decisions":[{"index":0,"verdict":"element","kind":"module","reason":"不超过50字","confidence":0.9}]}

硬性要求：
1. 每个输入 index 必须且只能出现一次；
2. verdict 只能是 element / not_element；
3. kind 只能是上述八类之一或 null；
4. confidence 是 0 到 1 之间的小数；
5. 不要输出 JSON 之外的任何文字。"""

    user = "候选块（JSON）：\n" + json.dumps(
        payload,
        ensure_ascii=False,
        indent=2,
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def build_same_element_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    """构建“两个设计要素是否同一设计对象”的提示词。"""
    system = """你是软件设计说明的审查员。请判断每一对设计要素是否描述同一个设计对象。

判定标签：
- same：两个要素指向同一个模块/页面/数据库表/接口/算法/约束，只是措辞、章节或来源不同。
- different：两个要素是不同对象，或编号、层级、所属域不同。

判定原则：
1. 编号不同且都属于明确对象时，通常 different。
2. 名称相同但域不同，判 different。
3. 父子模块不是 same，而是两个层级。
4. 只输出严格 JSON，不要 Markdown，不要前后解释。

输出格式：
{"decisions":[{"index":0,"verdict":"same","confidence":0.9,"reason":"简短理由"}]}

硬性要求：
1. 每个输入 index 必须且只能出现一次；
2. verdict 只能是 same / different；
3. confidence 是 0 到 1 之间的小数。"""

    user = "设计要素对（JSON）：\n" + json.dumps(
        payload,
        ensure_ascii=False,
        indent=2,
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def build_design_extract_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    """构建“从正文抽取设计要素字段”的提示词。"""
    ...


def build_mapping_judge_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    """构建“原子需求对候选要素裁决”的提示词。"""
    system = """你是软件需求与设计一致性分析员。
给定一条原子需求和最多 8 个候选设计要素，请判断每个候选与需求的关系。

关系只能是：
- satisfy：设计明确、完整地实现了该原子需求。
- partial：设计只实现了一部分，或缺少条件/指标/接口。
- contradict：设计与需求冲突（行为、阈值、协议、对象不一致）。
- uncertain：证据不足，无法可靠判断。

判定原则：
1. 只依据给出的候选要素内容，不要引用候选之外的设计。
2. evidence.atom 必须是原子需求原文的连续片段。
3. evidence.element 必须是候选要素原文的连续片段。
4. 设计只写占位符或只有名称没有内容时，倾向 uncertain/partial。
5. 最多返回 3 条 verdict；没有相关候选时 unmatched=true。
6. 只输出严格 JSON，不要 Markdown，不要前后解释。

输出格式：
{"unmatched": false, "verdicts":[{"element":"候选的 element_key","relation":"satisfy","confidence":0.9,"evidence":{"atom":"原文片段","element":"原文片段"},"rationale":"简短理由"}]}"""

    user = "原子需求与候选（JSON）：\n" + json.dumps(
        payload,
        ensure_ascii=False,
        indent=2,
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def build_reverse_judge_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    """构建“无入边要素是否有需求依据”的提示词。"""
    system = """你是软件需求一致性分析员。
给定一个没有任何正向映射的设计要素，以及若干需求单元，请判断它是否有需求依据。

判定标签：
- has_basis：某个需求单元明确要求了该设计要素的能力，能够指出对应需求。
- platform：该要素是平台级/公共能力（日志、认证、配置、基础框架等），不直接对应单条需求，但属于合理支撑。
- no_basis：既没有需求依据，也不是公共平台能力，属于无依据设计。

判定原则：
1. 只有能在需求单元中找到明确依据时，才判 has_basis。
2. 通用技术组件、框架、基础设施判 platform。
3. 业务功能找不到对应需求时判 no_basis。
4. 只输出严格 JSON，不要 Markdown，不要前后解释。

输出格式：
{"verdict":"has_basis","atom_ref":"REQ-1","relation":"satisfy","evidence":{"atom":"需求原文片段","element":"设计原文片段"},"rationale":"简短理由"}

要求：
1. verdict 只能是 has_basis / platform / no_basis；
2. has_basis 时 atom_ref 填对应需求编号，relation 取 satisfy/partial/uncertain；
3. 其他 verdict 时 atom_ref 和 relation 为 null；
4. 不要输出 JSON 之外的任何文字。"""

    user = "设计要素与需求单元（JSON）：\n" + json.dumps(
        payload,
        ensure_ascii=False,
        indent=2,
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
