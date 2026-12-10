"""工具契约：每个工具的参数 schema、权限、读写分级、可被哪些 Skill 使用。

读写分级的意义：
- read  ：只查不改，模型可自由调用
- write ：会改动业务数据，必须走「prepare 预览 → 用户确认 → confirm 执行」，并留下撤销信息
- mcp   ：实现部署在独立 MCP 服务进程，经 mcp_client 调用
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# 三个 Skill 的标识
SKILL_MEDICATION = "medication"  # 用药合规
SKILL_FIELD_ENTRY = "field_entry"  # 现场农事代录与标签合规
SKILL_LABEL_REVIEW = "label_review"  # 农药标签与适用性审查
SKILL_LEDGER = "ledger"  # 台账与处置
SKILL_BLOCKED_LOTS = "blocked_lots"  # 采收批次阻断清单
SKILL_POLICY = "policy"  # 制度问答
SKILL_HARVEST = "harvest"  # 成熟预测与采收批次
SKILL_TRACE = "traceability"  # 客户索证与追溯
SKILL_WEATHER = "weather"  # 天气与农事窗口

ALL_ROLES = ("admin", "operator", "qc")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    title: str
    description: str
    properties: dict[str, dict[str, Any]] = field(default_factory=dict)
    required: tuple[str, ...] = ()
    kind: str = "read"  # read | write | mcp
    roles: tuple[str, ...] = ALL_ROLES
    skills: tuple[str, ...] = ()  # 空表示所有 Skill 可用

    def json_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": self.properties,
            "required": list(self.required),
        }

    def tool_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.json_schema(),
            },
        }


def _p(type_: str, desc: str, **extra: Any) -> dict[str, Any]:
    return {"type": type_, "description": desc, **extra}


SPECS: dict[str, ToolSpec] = {}


def _add(spec: ToolSpec) -> None:
    SPECS[spec.name] = spec


# ---------------------------------------------------------------- 用药合规
_add(
    ToolSpec(
        name="find_cycles",
        title="查找种植茬口",
        description=(
            "按作物名称、地块编码或基地编码查找种植茬口，返回 crop_cycle_id。"
            "写入施药记录前必须先确认茬口，不能凭猜测填 id。"
        ),
        properties={
            "crop": _p("string", "作物名称，如 黄瓜、番茄、菠菜"),
            "plot_code": _p("string", "地块编码，如 A3-03"),
            "base_code": _p("string", "基地编码，如 DEMO-01"),
        },
        skills=(SKILL_MEDICATION, SKILL_FIELD_ENTRY, SKILL_LEDGER, SKILL_POLICY),
    )
)

_add(
    ToolSpec(
        name="list_recent_sprays",
        title="查询近期施药记录",
        description="查询指定茬口或作物的近期施药记录，含药剂、剂量、登记证号与确认状态。",
        properties={
            "crop": _p("string", "作物名称"),
            "plot_code": _p("string", "地块编码"),
            "cycle_id": _p("integer", "茬口 id（优先使用）"),
            "days": _p("integer", "回溯天数，默认 30"),
            "limit": _p("integer", "返回条数，默认 5"),
        },
        skills=(SKILL_MEDICATION, SKILL_FIELD_ENTRY, SKILL_LEDGER),
    )
)

_add(
    ToolSpec(
        name="get_pesticide_registration",
        title="查询农药登记证",
        description=(
            "按药剂名称或登记证号查询登记信息：核准作物、各作物安全间隔期、"
            "每亩最大用量、每季最多使用次数。判断能否在指定作物上使用必须调用本工具。"
        ),
        properties={
            "pesticide": _p("string", "药剂名称，如 吡虫啉、霜脲氰"),
            "reg_no": _p("string", "登记证号，如 PD20090123"),
        },
        skills=(SKILL_MEDICATION, SKILL_FIELD_ENTRY, SKILL_POLICY),
    )
)

_add(
    ToolSpec(
        name="review_pesticide_label",
        title="审查农药标签与适用性",
        description=(
            "按登记证号或药剂名称审查标签适用性：核对有效期、适用作物、"
            "安全间隔期、最大剂量和使用次数，并列出当前已使用该药的茬口和批次。"
            "信息不足或存在多个登记版本时不得猜测。"
        ),
        properties={
            "reg_no": _p("string", "登记证号，如 DEMO-INS-01"),
            "pesticide": _p("string", "农药名称或别名，如 吡虫啉"),
            "crop_code": _p("string", "目标作物编码，如 PEPPER；可省略"),
            "include_usage": _p("boolean", "是否汇总当前使用情况，默认 true"),
        },
        skills=(SKILL_LABEL_REVIEW, SKILL_FIELD_ENTRY),
    )
)

_add(
    ToolSpec(
        name="search_knowledge",
        title="检索制度知识库",
        description="检索制度文档，回答安全间隔期、放行规则、记录规范等依据类问题。",
        properties={
            "query": _p("string", "检索问题，尽量具体"),
            "top_k": _p("integer", "返回片段数，默认 4"),
        },
        required=("query",),
        skills=(SKILL_MEDICATION, SKILL_FIELD_ENTRY, SKILL_LEDGER, SKILL_POLICY),
    )
)

_add(
    ToolSpec(
        name="create_spray_event",
        title="新增施药记录（写）",
        description=(
            "把一段用药情况写入施药台账。需要茬口 id、施药日期、原始描述和药剂条目。"
            "该操作会改动数据，必须先向用户展示将要写入的内容并取得确认。"
        ),
        properties={
            "cycle_id": _p("integer", "茬口 id，必须来自 find_cycles"),
            "spray_date": _p("string", "施药日期，格式 YYYY-MM-DD"),
            "raw_text": _p("string", "原始描述，如「3号棚打了吡虫啉20毫升」"),
            "items": _p(
                "array",
                "药剂条目列表",
                items={
                    "type": "object",
                    "properties": {
                        "reg_no": _p("string", "登记证号"),
                        "dose": _p("number", "用量数值"),
                        "dose_unit": _p("string", "用量单位，如 ml/亩、g/亩"),
                    },
                    "required": ["reg_no"],
                },
            ),
            "operator": _p("string", "施药人，缺省取当前账号"),
        },
        required=("cycle_id", "spray_date", "raw_text", "items"),
        kind="write",
        skills=(SKILL_MEDICATION, SKILL_FIELD_ENTRY),
    )
)

# ---------------------------------------------------------------- 台账与处置
_add(
    ToolSpec(
        name="list_harvest_candidates",
        title="查询即将采收的作物和地块",
        description=(
            "根据定植日、品种成熟周期和农药安全间隔期，列出即将进入采收窗口的地块。"
            "只返回系统计算出的候选，不允许猜测缺失日期。"
        ),
        properties={
            "horizon_days": _p("integer", "未来多少天内，默认 30 天"),
            "crop": _p("string", "按作物名称过滤，可省略"),
            "limit": _p("integer", "最多返回条数，默认 20"),
        },
        skills=(SKILL_HARVEST,),
    )
)

_add(
    ToolSpec(
        name="create_harvest_lot_from_forecast",
        title="从预测结果创建采收批次草稿（写）",
        description=(
            "用户确认某条预测结果后，创建 planned 状态的采收批次草稿。"
            "必须使用 list_harvest_candidates 返回的 cycle_id。"
            "该操作不会放行，仍需后续检测、核查和 QC 签字。"
        ),
        properties={
            "cycle_id": _p("integer", "种植茬口 id，必须来自预测候选"),
            "planned_harvest_date": _p(
                "string", "计划采收日 YYYY-MM-DD，可省略并使用综合最早可采日"
            ),
            "quantity": _p("number", "预计采收数量，可省略"),
            "quantity_unit": _p("string", "数量单位，默认公斤"),
        },
        required=("cycle_id",),
        kind="write",
        roles=("operator",),
        skills=(SKILL_HARVEST,),
    )
)

_add(
    ToolSpec(
        name="list_harvest_lots",
        title="查询采收批次",
        description="按状态、作物、月份查询采收批次，返回批次号、状态、计划采收日。",
        properties={
            "status": _p("string", "批次状态：planned/pending_release/released/suspended"),
            "crop": _p("string", "作物名称"),
            "month": _p("string", "计划采收月份，格式 YYYY-MM"),
            "limit": _p("integer", "返回条数，默认 10"),
        },
        skills=(SKILL_LEDGER,),
    )
)

_add(
    ToolSpec(
        name="get_lot_check",
        title="查看批次核查结论",
        description="按批次号查看最近一次核查的门禁结论、问题码与证据摘要。",
        properties={"lot_no": _p("string", "批次号，如 H-20261102-001")},
        required=("lot_no",),
        skills=(SKILL_LEDGER,),
    )
)

_add(
    ToolSpec(
        name="list_residue_tests",
        title="查询残留检测记录",
        description="按批次号或月份查询农药残留检测记录，含结果、限量值、是否合格。",
        properties={
            "lot_no": _p("string", "批次号"),
            "month": _p("string", "检测月份，格式 YYYY-MM"),
            "passed": _p("boolean", "只看合格(true)或只看超标(false)"),
            "limit": _p("integer", "返回条数，默认 10"),
        },
        skills=(SKILL_LEDGER,),
    )
)

_add(
    ToolSpec(
        name="verify_test_reports",
        title="核验多份检测报告",
        description=(
            "核验一个批次、一份报告或某月检测报告：检查报告归属、QC状态、"
            "抽样/检测日期、原始附件、不合格项目、最近施药覆盖和采前时间冲突。"
            "返回阻断问题、提示问题和 QC 复核清单。"
        ),
        properties={
            "lot_no": _p("string", "批次号，如 H-20261128-STRAWB"),
            "report_no": _p("string", "报告编号，如 DEMO-RPT-2026-D20"),
            "month": _p("string", "报告月份，格式 YYYY-MM"),
            "status": _p(
                "string",
                "复核状态",
                enum=["pending_review", "approved", "rejected"],
            ),
            "limit": _p("integer", "最多核验报告数，默认 30"),
        },
        skills=(SKILL_LEDGER,),
    )
)

_add(
    ToolSpec(
        name="list_corrective_tasks",
        title="查询处置任务",
        description="查询处置任务清单，可按批次号和状态过滤。",
        properties={
            "lot_no": _p("string", "批次号"),
            "status": _p("string", "状态：open/processing/closed"),
            "limit": _p("integer", "返回条数，默认 10"),
        },
        skills=(SKILL_LEDGER,),
    )
)

_add(
    ToolSpec(
        name="create_corrective_task",
        title="新建处置任务（写）",
        description=(
            "为某批次创建处置任务（复检 retest / 延采 delay / 扣留 hold）。"
            "仅在存在明确问题时使用，必须说明问题码与处置方式。"
        ),
        properties={
            "lot_no": _p("string", "批次号"),
            "issue_code": _p(
                "string", "问题码，如 RESIDUE_EXCEEDED、PHI_NOT_SATISFIED、CROP_NOT_APPROVED"
            ),
            "disposition_type": _p("string", "处置方式：retest/delay/hold"),
            "description": _p("string", "处置说明"),
            "due_date": _p("string", "期限，格式 YYYY-MM-DD，可省略"),
        },
        required=("lot_no", "issue_code", "disposition_type", "description"),
        kind="write",
        skills=(SKILL_LEDGER,),
    )
)

_add(
    ToolSpec(
        name="close_corrective_task",
        title="关闭处置任务（写）",
        description="关闭一条已完成的处置任务，需说明复核结论。",
        properties={
            "task_id": _p("integer", "处置任务 id"),
            "note": _p("string", "复核说明"),
        },
        required=("task_id", "note"),
        kind="write",
        skills=(SKILL_LEDGER,),
    )
)

_add(
    ToolSpec(
        name="rerun_lot_check",
        title="重新核查批次（写）",
        description=(
            "对批次重新执行放行核查。会新增核查记录、可能改变批次状态，"
            "并自动生成处置任务与预警，因此系统只生成待确认预览，用户确认后才生效。"
            "用户明确要求重新核查时直接调用本工具，不要先查一遍再反问是否执行。"
        ),
        properties={"lot_no": _p("string", "批次号")},
        required=("lot_no",),
        kind="write",
        skills=(SKILL_LEDGER,),
    )
)

_add(
    ToolSpec(
        name="export_ledger",
        title="导出台账文件",
        description=(
            "导出台账为 CSV 文件并返回下载标识。"
            "kind 取值：lots（批次）、tests（检测）、tasks（处置）、certificates（合格证）。"
        ),
        properties={
            "kind": _p("string", "台账类型：lots/tests/tasks/certificates", enum=["lots", "tests", "tasks", "certificates"]),
        },
        required=("kind",),
        kind="read",
        roles=("admin", "operator", "qc"),
        skills=(SKILL_LEDGER,),
    )
)

# ---------------------------------------------------------------- 客户索证与追溯
_add(
    ToolSpec(
        name="list_blocked_harvest_lots",
        title="生成采收批次阻断清单",
        description=(
            "查询当前不能放行的采收批次，汇总核查结论、阻断原因、计划采收日、"
            "未闭环任务和责任角色，用于下载 CSV 阻断清单。"
        ),
        properties={
            "month": _p("string", "计划采收月份，格式 YYYY-MM；省略则查当前活跃批次"),
            "limit": _p("integer", "最多返回批次数量，默认 200"),
            "include_needs_review": _p(
                "boolean",
                "是否把 needs_review 也列为风险批次，默认 false",
            ),
        },
        skills=(SKILL_BLOCKED_LOTS,),
    )
)

_add(
    ToolSpec(
        name="build_traceability_dossier",
        title="构建客户索证与追溯案卷",
        description=(
            "按采收批次号或合格证号汇总产品来源、用药、有效检测报告、核查结论、"
            "合格证、出库去向和公开验真码，同时列出证据缺口。"
            "客户版材料不包含内部处理人、处置任务和内部备注。"
        ),
        properties={
            "lot_no": _p("string", "采收批次号，如 H-20261112-001"),
            "cert_no": _p("string", "合格证号，如 QC-20261111-A14B90"),
            "customer_name": _p("string", "索证单位名称，可省略"),
        },
        skills=(SKILL_TRACE,),
    )
)

# ---------------------------------------------------------------- 天气风险
_add(
    ToolSpec(
        name="get_weather_forecast",
        title="查询天气与农事风险",
        description=(
            "查询默认天气地点未来逐日气温、降雨、降水概率和大风情况，"
            "返回天气风险标记。第一版默认研判地点为安徽省阜阳市太和县。"
        ),
        properties={
            "days": _p("integer", "预报天数 1-14，默认 7"),
        },
        skills=(SKILL_WEATHER,),
    )
)

# ---------------------------------------------------------------- MCP 工具
_add(
    ToolSpec(
        name="query_residue_statistics",
        title="残留检测统计（MCP）",
        description=(
            "统计某月残留检测的合格率与超标清单，可按基地过滤。"
            "由独立 MCP 服务提供，适合做汇总与趋势判断。"
        ),
        properties={
            "month": _p("string", "月份，格式 YYYY-MM"),
            "base_code": _p("string", "基地编码，可省略"),
        },
        required=("month",),
        kind="mcp",
        skills=(SKILL_LEDGER, SKILL_POLICY),
    )
)

_add(
    ToolSpec(
        name="query_lot_snapshot",
        title="批次快照（MCP）",
        description="一次性取批次的状态、核查结论、最近检测与未闭环任务数。",
        properties={"lot_no": _p("string", "批次号")},
        required=("lot_no",),
        kind="mcp",
        skills=(SKILL_LEDGER, SKILL_MEDICATION),
    )
)

_add(
    ToolSpec(
        name="read_sop_document",
        title="读取SOP制度原文（MCP）",
        description=(
            "读取制度文档全文。doc_id：SOP-01 采收放行管理办法、SOP-02 农药安全间隔期管理规定、"
            "SOP-03 常用农药名称与别名对照表。"
        ),
        properties={
            "doc_id": _p(
                "string", "文档编号，如 SOP-02", enum=["SOP-01", "SOP-02", "SOP-03"]
            )
        },
        required=("doc_id",),
        kind="mcp",
        skills=(SKILL_POLICY,),
    )
)

_add(
    ToolSpec(
        name="list_pesticide_registrations",
        title="农药登记证清单（MCP）",
        description="列出全部农药登记证及核准作物与安全间隔期，可按药剂名过滤。",
        properties={"keyword": _p("string", "药剂名称关键字，可省略")},
        kind="mcp",
        skills=(SKILL_MEDICATION, SKILL_POLICY),
    )
)


def get_spec(name: str) -> ToolSpec | None:
    return SPECS.get(name)


def specs_for_skill(skill: str | None = None) -> list[ToolSpec]:
    """按 Skill 过滤可用工具，实现「每个 Skill 工具集互不干扰」。"""
    if skill is None:
        return list(SPECS.values())
    return [s for s in SPECS.values() if not s.skills or skill in s.skills]


def tool_schemas(skill: str | None = None) -> list[dict[str, Any]]:
    return [spec.tool_schema() for spec in specs_for_skill(skill)]


def catalog() -> list[dict[str, Any]]:
    """给前端展示的工具清单。"""
    return [
        {
            "name": s.name,
            "title": s.title,
            "description": s.description,
            "kind": s.kind,
            "required": list(s.required),
            "skills": list(s.skills),
            "roles": list(s.roles),
        }
        for s in SPECS.values()
    ]


__all__ = [
    "SKILL_LEDGER",
    "SKILL_HARVEST",
    "SKILL_MEDICATION",
    "SKILL_FIELD_ENTRY",
    "SKILL_LABEL_REVIEW",
    "SKILL_BLOCKED_LOTS",
    "SKILL_POLICY",
    "SKILL_TRACE",
    "SKILL_WEATHER",
    "SPECS",
    "ToolSpec",
    "catalog",
    "get_spec",
    "specs_for_skill",
    "tool_schemas",
]
