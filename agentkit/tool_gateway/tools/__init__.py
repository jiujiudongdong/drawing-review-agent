"""agentkit.tool_gateway.tools — 演示工具集合（import 自动注册）。"""

# 导入即触发 @register 装饰器，让演示工具自动进 REGISTRY
from . import demo_tools, review  # noqa: F401
