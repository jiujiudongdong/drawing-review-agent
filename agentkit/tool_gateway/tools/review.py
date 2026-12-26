"""Read-only tool for the actual local PDF review workflow."""

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agentkit.data_platform.reviews import next_checks
from agentkit.tool_gateway.models import ToolResult
from agentkit.tool_gateway.registry import register


class ReviewQueueArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    review_trace: str = Field(pattern=r"^[a-f0-9]{32}$", description="审图接口返回的本页追踪编号")


@register(
    name="review_queue",
    description="查看本页的待复核项，按异常、人工检查、已检出字段排序。仅提示下一步，不自动修改复核结果。",
    target="direct",
    args_model=ReviewQueueArgs,
)
def review_queue(args: dict, trace_id=None, **kwargs):
    try:
        request = ReviewQueueArgs.model_validate(args)
    except ValidationError:
        return ToolResult.fail(msg="审图编号格式不正确", code="INVALID_ARGS")
    queue = next_checks(request.review_trace)
    if queue is None:
        return ToolResult.fail(msg="未找到审图记录", code="NOT_FOUND")
    return ToolResult.success(data=queue, msg="已读取复核进度")
