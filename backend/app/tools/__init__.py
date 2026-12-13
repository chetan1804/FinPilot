"""Typed agent tools (Phase 3)."""

from __future__ import annotations

from app.tools.action_tools import ACTION_TOOLS
from app.tools.base import ActionPreview, Tool, ToolContext, ToolError, ToolRegistry, ToolResult
from app.tools.emergency_tools import EMERGENCY_TOOLS
from app.tools.family_tools import FAMILY_TOOLS
from app.tools.finance_tools import READ_TOOLS
from app.tools.goal_tools import GOAL_TOOLS
from app.tools.health_tools import HEALTH_TOOLS
from app.tools.insurance_tools import INSURANCE_TOOLS
from app.tools.knowledge_tools import KNOWLEDGE_TOOLS
from app.tools.networth_tools import NETWORTH_TOOLS
from app.tools.portfolio_tools import PORTFOLIO_TOOLS
from app.tools.retirement_tools import RETIREMENT_TOOLS
from app.tools.simulation_tools import SIM_TOOLS
from app.tools.sql_tool import SQL_TOOLS
from app.tools.tax_saver_tools import TAX_SAVER_TOOLS
from app.tools.tax_tools import TAX_TOOLS
from app.tools.upcoming_tools import UPCOMING_TOOLS


def default_registry() -> ToolRegistry:
    return ToolRegistry(
        [
            *READ_TOOLS,
            *SQL_TOOLS,
            *KNOWLEDGE_TOOLS,
            *SIM_TOOLS,
            *PORTFOLIO_TOOLS,
            *TAX_TOOLS,
            *TAX_SAVER_TOOLS,
            *NETWORTH_TOOLS,
            *HEALTH_TOOLS,
            *GOAL_TOOLS,
            *RETIREMENT_TOOLS,
            *UPCOMING_TOOLS,
            *INSURANCE_TOOLS,
            *EMERGENCY_TOOLS,
            *FAMILY_TOOLS,
            *ACTION_TOOLS,
        ]
    )


__all__ = [
    "ActionPreview",
    "Tool",
    "ToolContext",
    "ToolError",
    "ToolRegistry",
    "ToolResult",
    "default_registry",
]
