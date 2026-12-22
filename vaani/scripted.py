"""A stand-in for Claude that follows a fixed script. No keys, no cost, no intelligence.

It lets the demo and the tests run the real tools, rules and database for free.
Only what Vaani "decides" is scripted.
"""

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage


class ScriptedModel:
    """Each step is a sentence to say, or (tool name, inputs). Inputs may be a function,
    for values that are only known while running, such as a slot number."""

    def __init__(self, steps: list):
        self.steps = list(steps)
        self.seen: list = []  # what the model was sent, so tests can look

    def bind_tools(self, tools):
        return self

    async def astream(self, messages):
        self.seen.append(messages)
        step = self.steps.pop(0)
        if isinstance(step, str):
            for word in step.split(" "):
                yield AIMessageChunk(word + " ")
        else:
            name, args = step
            args = args() if callable(args) else args
            call_id = f"step-{len(self.seen)}"
            yield AIMessageChunk("", tool_calls=[{"name": name, "args": args, "id": call_id}])

    async def ainvoke(self, messages):
        return AIMessage("Scripted summary.")


def last_tool_result(model: ScriptedModel) -> ToolMessage:
    return [m for m in model.seen[-1] if isinstance(m, ToolMessage)][-1]
